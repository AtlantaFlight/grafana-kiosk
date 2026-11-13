// Package control implements the HTTP control API used by the Home Assistant
// integration: switching dashboards per display, flashing displays and
// playing audio.
package control

import (
	"context"
	"fmt"
	"log"
	"net/url"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/chromedp/chromedp"

	"github.com/grafana/grafana-kiosk/pkg/kiosk/config"
	"github.com/grafana/grafana-kiosk/pkg/kiosk/login/shared"
)

// Display is the controllable state of one kiosk browser window. It
// implements shared.Controller.
type Display struct {
	ID      string
	Name    string
	Presets []config.Preset
	cfg     config.Config // display-specific config used to build kiosk URLs

	commands chan shared.Command

	mu         sync.Mutex
	url        string // URL last requested (without kiosk parameters)
	preset     string // preset last requested, "" when a custom URL is shown
	currentURL string // URL the browser last reported
	online     bool
	flashUntil time.Time
	flash      FlashOptions
}

// DisplayStatus is the JSON representation of a display.
type DisplayStatus struct {
	ID         string   `json:"id"`
	Name       string   `json:"name"`
	URL        string   `json:"url"`
	CurrentURL string   `json:"current_url"`
	Preset     string   `json:"preset"`
	Presets    []string `json:"presets"`
	Online     bool     `json:"online"`
}

// NewDisplay creates a display. cfg is the display's own copy of the kiosk
// configuration; its Target.URL is the startup URL.
func NewDisplay(id, name string, cfg config.Config, presets []config.Preset) *Display {
	d := &Display{
		ID:       id,
		Name:     name,
		Presets:  presets,
		cfg:      cfg,
		commands: make(chan shared.Command, 8),
		url:      cfg.Target.URL,
	}
	d.preset = MatchPreset(presets, cfg.Target.URL)
	return d
}

// Commands implements shared.Controller.
func (d *Display) Commands() <-chan shared.Command { return d.commands }

// SetOnline implements shared.Controller.
func (d *Display) SetOnline(online bool) {
	d.mu.Lock()
	d.online = online
	d.mu.Unlock()
}

// ObserveURL implements shared.Controller.
func (d *Display) ObserveURL(u string) {
	d.mu.Lock()
	d.currentURL = u
	d.mu.Unlock()
}

// URL returns the URL the display should show (used when (re)starting the browser).
func (d *Display) URL() string {
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.url
}

// Status returns a snapshot of the display state.
func (d *Display) Status() DisplayStatus {
	d.mu.Lock()
	defer d.mu.Unlock()
	names := make([]string, 0, len(d.Presets))
	for _, p := range d.Presets {
		names = append(names, p.Name)
	}
	return DisplayStatus{
		ID: d.ID, Name: d.Name, URL: d.url, CurrentURL: d.currentURL,
		Preset: d.preset, Presets: names, Online: d.online,
	}
}

// ErrUnknownPreset is returned when a preset name does not exist on a display.
var ErrUnknownPreset = fmt.Errorf("unknown preset")

// ShowPreset switches the display to the named preset.
func (d *Display) ShowPreset(name string) error {
	for _, p := range d.Presets {
		if strings.EqualFold(p.Name, name) {
			d.navigate(p.URL, p.Name, true)
			return nil
		}
	}
	return fmt.Errorf("%w %q", ErrUnknownPreset, name)
}

// ShowURL switches the display to u. With kiosk set, the configured kiosk
// parameters (kiosk mode, autofit, hidden controls) are appended.
func (d *Display) ShowURL(u string, kiosk bool) error {
	parsed, err := url.ParseRequestURI(u)
	if err != nil || (parsed.Scheme != "http" && parsed.Scheme != "https") {
		return fmt.Errorf("invalid URL %q", u)
	}
	d.navigate(u, MatchPreset(d.Presets, u), kiosk)
	return nil
}

func (d *Display) navigate(rawURL, preset string, kiosk bool) {
	d.mu.Lock()
	d.url, d.preset = rawURL, preset
	d.mu.Unlock()

	target := rawURL
	if kiosk {
		target = d.kioskURL(rawURL)
	}
	log.Printf("[%s] navigating to %s", d.ID, target)
	d.send(func(ctx context.Context) error {
		if d.URL() != rawURL {
			return nil // superseded by a newer request while queued
		}
		if err := chromedp.Run(ctx, chromedp.Navigate(target)); err != nil {
			return err
		}
		// A navigation removes any flash overlay; put it back if it should
		// still be running (e.g. "flash, then switch dashboard").
		return d.runFlash(ctx)
	})
}

// kioskURL applies the same kiosk parameters grafana-kiosk adds at startup.
func (d *Display) kioskURL(rawURL string) string {
	c := d.cfg
	c.Target.URL = rawURL
	c.Target.IsPlayList = strings.Contains(rawURL, "/playlists/play/")
	return shared.GenerateURL(&c)
}

// Reload reloads the current page.
func (d *Display) Reload() {
	d.send(func(ctx context.Context) error {
		return chromedp.Run(ctx, chromedp.Reload())
	})
}

// FlashOptions controls the attention flash overlay.
type FlashOptions struct {
	Color    string `json:"color"`     // #rrggbb
	Count    int    `json:"count"`     // number of pulses
	PeriodMS int    `json:"period_ms"` // duration of one pulse
}

var colorRe = regexp.MustCompile(`^#[0-9a-fA-F]{6}$`)

// Normalize fills defaults and validates the options.
func (o *FlashOptions) Normalize() error {
	if o.Color == "" {
		o.Color = "#ff0000"
	}
	if !colorRe.MatchString(o.Color) {
		return fmt.Errorf("color must be #rrggbb, got %q", o.Color)
	}
	if o.Count == 0 {
		o.Count = 5
	}
	if o.PeriodMS == 0 {
		o.PeriodMS = 800
	}
	if o.Count < 1 || o.Count > 100 {
		return fmt.Errorf("count must be 1-100")
	}
	if o.PeriodMS < 100 || o.PeriodMS > 10000 {
		return fmt.Errorf("period_ms must be 100-10000")
	}
	return nil
}

// Flash pulses a full-screen colour overlay over the dashboard. Options must
// be normalized.
func (d *Display) Flash(o FlashOptions) {
	d.mu.Lock()
	d.flash = o
	d.flashUntil = time.Now().Add(time.Duration(o.Count*o.PeriodMS) * time.Millisecond)
	d.mu.Unlock()
	d.send(d.runFlash)
}

// runFlash shows the pulses of the current flash that have not elapsed yet.
func (d *Display) runFlash(ctx context.Context) error {
	d.mu.Lock()
	o := d.flash
	remaining := time.Until(d.flashUntil)
	d.mu.Unlock()
	if o.PeriodMS == 0 {
		return nil
	}
	o.Count = int((remaining + time.Duration(o.PeriodMS)*time.Millisecond/2) / (time.Duration(o.PeriodMS) * time.Millisecond))
	if o.Count < 1 {
		return nil
	}
	return chromedp.Run(ctx, chromedp.Evaluate(flashScript(o), nil))
}

// flashScript returns JS that pulses a click-through overlay o.Count times.
// o.Color is validated by Normalize, so it is safe to embed.
func flashScript(o FlashOptions) string {
	return fmt.Sprintf(`(() => {
  const id = "__grafana_kiosk_flash";
  document.getElementById(id)?.remove();
  const el = document.createElement("div");
  el.id = id;
  el.style.cssText = "position:fixed;inset:0;z-index:2147483647;pointer-events:none;opacity:0;background:%s";
  document.documentElement.appendChild(el);
  const a = el.animate([{opacity: 0}, {opacity: 0.85}, {opacity: 0}],
    {duration: %d, iterations: %d, easing: "ease-in-out"});
  a.onfinish = () => el.remove();
  return true;
})()`, o.Color, o.PeriodMS, o.Count)
}

// send queues cmd for the browser loop. When the browser is not running the
// command is dropped; the requested URL is still used when it (re)starts.
func (d *Display) send(cmd shared.Command) {
	select {
	case d.commands <- cmd:
	default:
		log.Printf("[%s] command queue full, dropping command", d.ID)
	}
}

// kioskParams are added by grafana-kiosk or Grafana itself and are ignored
// when matching a URL against presets.
var kioskParams = map[string]bool{
	"kiosk": true, "autofitpanels": true, "inactive": true, "hideLogo": true,
	"_dash.hideLinks": true, "_dash.hidePlaylistNav": true,
	"_dash.hideTimePicker": true, "_dash.hideVariables": true,
}

// MatchPreset returns the name of the preset that best matches u: same host
// and path, and every query parameter set in the preset has the same value
// in u. Returns "" when nothing matches.
func MatchPreset(presets []config.Preset, u string) string {
	target, err := url.Parse(u)
	if err != nil {
		return ""
	}
	tq := target.Query()
	best, bestScore := "", -1
	for _, p := range presets {
		pu, err := url.Parse(p.URL)
		if err != nil || pu.Host != target.Host || strings.TrimRight(pu.Path, "/") != strings.TrimRight(target.Path, "/") {
			continue
		}
		score := 0
		for k, vs := range pu.Query() {
			if kioskParams[k] {
				continue
			}
			if strings.Join(tq[k], ",") != strings.Join(vs, ",") {
				score = -1
				break
			}
			score++
		}
		if score > bestScore {
			best, bestScore = p.Name, score
		}
	}
	return best
}

// Config returns the display's kiosk configuration pointing at the URL the
// display should currently show.
func (d *Display) Config() config.Config {
	c := d.cfg
	c.Target.URL = d.URL()
	c.Target.IsPlayList = d.cfg.Target.IsPlayList || strings.Contains(c.Target.URL, "/playlists/play/")
	return c
}

// BuildDisplays creates the displays described by cfg.Displays. Without a
// displays section a single display "1" mirrors the classic configuration.
func BuildDisplays(cfg config.Config) ([]*Display, error) {
	specs := cfg.Displays
	if len(specs) == 0 {
		specs = []config.Display{{ID: "1", Name: "Display"}}
	}
	seen := map[string]bool{}
	out := make([]*Display, 0, len(specs))
	for i, s := range specs {
		if s.ID == "" {
			s.ID = fmt.Sprint(i + 1)
		}
		if seen[s.ID] {
			return nil, fmt.Errorf("duplicate display id %q", s.ID)
		}
		seen[s.ID] = true
		if s.Name == "" {
			s.Name = "Display " + s.ID
		}

		c := cfg
		c.Displays = nil
		if s.WindowPosition != "" {
			c.General.WindowPosition = s.WindowPosition
		}
		if s.WindowSize != "" {
			c.General.WindowSize = s.WindowSize
		}
		if s.ScaleFactor != "" {
			c.General.ScaleFactor = s.ScaleFactor
		}

		presets := append(append([]config.Preset{}, cfg.Presets...), s.Presets...)
		names := map[string]bool{}
		for _, p := range presets {
			if p.Name == "" {
				return nil, fmt.Errorf("display %q: preset without a name", s.ID)
			}
			if names[strings.ToLower(p.Name)] {
				return nil, fmt.Errorf("display %q: duplicate preset %q", s.ID, p.Name)
			}
			names[strings.ToLower(p.Name)] = true
			if u, err := url.ParseRequestURI(p.URL); err != nil || (u.Scheme != "http" && u.Scheme != "https") {
				return nil, fmt.Errorf("display %q: preset %q has invalid url %q", s.ID, p.Name, p.URL)
			}
		}

		if s.URL != "" {
			c.Target.URL = s.URL
		}
		if s.Preset != "" {
			found := false
			for _, p := range presets {
				if strings.EqualFold(p.Name, s.Preset) {
					c.Target.URL, found = p.URL, true
				}
			}
			if !found {
				return nil, fmt.Errorf("display %q: startup preset %q not found", s.ID, s.Preset)
			}
		}
		out = append(out, NewDisplay(s.ID, s.Name, c, presets))
	}
	return out, nil
}
