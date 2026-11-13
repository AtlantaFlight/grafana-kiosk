package control

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/grafana/grafana-kiosk/pkg/kiosk/config"
)

var testPresets = []config.Preset{
	{Name: "NOC", URL: "https://grafana.example.com/d/noc/overview"},
	{Name: "NOC 24h", URL: "https://grafana.example.com/d/noc/overview?from=now-24h&to=now"},
	{Name: "Network", URL: "https://grafana.example.com/d/net/network?var-site=hq"},
}

func TestMatchPreset(t *testing.T) {
	cases := map[string]string{
		"https://grafana.example.com/d/noc/overview":                                "NOC",
		"https://grafana.example.com/d/noc/overview/?orgId=1&kiosk=1&autofitpanels": "NOC",
		"https://grafana.example.com/d/noc/overview?from=now-24h&to=now&kiosk=1":    "NOC 24h",
		"https://grafana.example.com/d/net/network?var-site=hq&orgId=1":             "Network",
		"https://grafana.example.com/d/net/network?var-site=branch":                 "",
		"https://grafana.example.com/d/other/x":                                     "",
		"https://other.example.com/d/noc/overview":                                  "",
	}
	for u, want := range cases {
		if got := MatchPreset(testPresets, u); got != want {
			t.Errorf("MatchPreset(%q) = %q, want %q", u, got, want)
		}
	}
}

func testConfig() config.Config {
	var c config.Config
	c.General.Mode = "full"
	c.General.AutoFit = true
	c.General.WindowPosition = "0,0"
	c.Target.URL = "https://grafana.example.com/d/noc/overview"
	c.Presets = testPresets[:2]
	c.Displays = []config.Display{
		{ID: "left", Name: "Left", Preset: "NOC"},
		{ID: "right", WindowPosition: "1920,0", Preset: "Network",
			Presets: []config.Preset{testPresets[2]}},
	}
	return c
}

func TestBuildDisplays(t *testing.T) {
	ds, err := BuildDisplays(testConfig())
	if err != nil {
		t.Fatal(err)
	}
	if len(ds) != 2 {
		t.Fatalf("got %d displays", len(ds))
	}
	left, right := ds[0], ds[1]
	if left.Status().Preset != "NOC" || len(left.Presets) != 2 {
		t.Errorf("left: %+v", left.Status())
	}
	if right.Name != "Display right" || right.Status().Preset != "Network" || len(right.Presets) != 3 {
		t.Errorf("right: %+v", right.Status())
	}
	if c := right.Config(); c.General.WindowPosition != "1920,0" || c.Target.URL != testPresets[2].URL {
		t.Errorf("right config: %s %s", c.General.WindowPosition, c.Target.URL)
	}

	bad := testConfig()
	bad.Displays[1].ID = "left"
	if _, err := BuildDisplays(bad); err == nil {
		t.Error("expected duplicate id error")
	}
	bad = testConfig()
	bad.Displays[0].Preset = "missing"
	if _, err := BuildDisplays(bad); err == nil {
		t.Error("expected missing preset error")
	}

	single := testConfig()
	single.Displays = nil
	ds, err = BuildDisplays(single)
	if err != nil || len(ds) != 1 || ds[0].ID != "1" || ds[0].URL() != single.Target.URL {
		t.Errorf("single display mode: %v %+v", err, ds)
	}
}

func TestFlashOptions(t *testing.T) {
	o := FlashOptions{}
	if err := o.Normalize(); err != nil || o.Color != "#ff0000" || o.Count != 5 || o.PeriodMS != 800 {
		t.Errorf("defaults: %+v %v", o, err)
	}
	for _, bad := range []FlashOptions{
		{Color: "red"}, {Color: "#ff0000;x"}, {Color: "#fff"}, {Count: 101}, {PeriodMS: 50},
	} {
		if err := bad.Normalize(); err == nil {
			t.Errorf("expected error for %+v", bad)
		}
	}
}

func do(t *testing.T, h http.Handler, method, path, token, body string) (int, map[string]any) {
	t.Helper()
	req := httptest.NewRequest(method, path, strings.NewReader(body))
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	var out map[string]any
	_ = json.Unmarshal(rec.Body.Bytes(), &out)
	return rec.Code, out
}

func TestAPI(t *testing.T) {
	ds, err := BuildDisplays(testConfig())
	if err != nil {
		t.Fatal(err)
	}
	hub := &Hub{ID: "abc", Name: "Office", Displays: ds, Token: "secret",
		Audio: NewAudio([]string{"sleep", "5"}, 0.5)}
	h := hub.Handler()

	if code, _ := do(t, h, "GET", "/healthz", "", ""); code != 200 {
		t.Errorf("healthz: %d", code)
	}
	if code, _ := do(t, h, "GET", "/api/status", "wrong", ""); code != 401 {
		t.Errorf("bad token: %d", code)
	}
	code, st := do(t, h, "GET", "/api/status", "secret", "")
	if code != 200 || st["name"] != "Office" || len(st["displays"].([]any)) != 2 {
		t.Fatalf("status: %d %v", code, st)
	}

	// preset switch updates state and queues one browser command
	code, d := do(t, h, "POST", "/api/displays/left/navigate", "secret", `{"preset":"noc 24h"}`)
	if code != 200 || d["preset"] != "NOC 24h" || d["url"] != testPresets[1].URL {
		t.Errorf("navigate preset: %d %v", code, d)
	}
	if len(ds[0].commands) != 1 {
		t.Errorf("expected 1 queued command, got %d", len(ds[0].commands))
	}

	// custom URL that matches a preset is reported as that preset
	code, d = do(t, h, "POST", "/api/displays/left/navigate", "secret", `{"url":"https://grafana.example.com/d/noc/overview?orgId=1"}`)
	if code != 200 || d["preset"] != "NOC" {
		t.Errorf("navigate url: %d %v", code, d)
	}
	code, d = do(t, h, "POST", "/api/displays/left/navigate", "secret", `{"url":"https://grafana.example.com/d/zzz"}`)
	if code != 200 || d["preset"] != "" {
		t.Errorf("navigate custom url: %d %v", code, d)
	}

	for _, tc := range []struct {
		path, body string
		want       int
	}{
		{"/api/displays/nope/navigate", `{"preset":"NOC"}`, 404},
		{"/api/displays/left/navigate", `{"preset":"Network"}`, 400}, // only on right
		{"/api/displays/left/navigate", `{"url":"javascript:alert(1)"}`, 400},
		{"/api/displays/left/navigate", `{}`, 400},
		{"/api/flash", `{"color":"');alert(1)//"}`, 400},
		{"/api/flash", `{"color":"#00ff00","count":3}`, 200},
		{"/api/displays/right/flash", `{}`, 200},
		{"/api/displays/right/reload", ``, 200},
		{"/api/audio/play", `{"url":"file:///etc/passwd"}`, 400},
	} {
		if code, out := do(t, h, "POST", tc.path, "secret", tc.body); code != tc.want {
			t.Errorf("%s %s: got %d want %d (%v)", tc.path, tc.body, code, tc.want, out)
		}
	}

	// audio: play starts the process, stop ends it
	code, a := do(t, h, "POST", "/api/audio/play", "secret", `{"url":"http://ha.local/tts.mp3","volume":0.3}`)
	if code != 200 || a["state"] != "playing" || a["volume"] != 0.3 {
		t.Fatalf("play: %d %v", code, a)
	}
	_, a = do(t, h, "POST", "/api/audio/stop", "secret", ``)
	if a["state"] != "idle" {
		t.Errorf("stop: %v", a)
	}
	_, a = do(t, h, "POST", "/api/audio/volume", "secret", `{"muted":true}`)
	if a["muted"] != true || a["volume"] != 0.3 {
		t.Errorf("volume: %v", a)
	}
}

func TestAudioFinishes(t *testing.T) {
	a := NewAudio([]string{"true", "{url}", "{volume}"}, 1)
	if err := a.Play("http://x/y.mp3"); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(3 * time.Second)
	for a.Status().State != "idle" {
		if time.Now().After(deadline) {
			t.Fatal("player did not return to idle")
		}
		time.Sleep(20 * time.Millisecond)
	}
	if err := NewAudio([]string{"/nonexistent/player"}, 1).Play("http://x"); err == nil {
		t.Error("expected error for missing player")
	}
}
