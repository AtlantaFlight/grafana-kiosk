package control

import (
	"fmt"
	"log"
	"os/exec"
	"strconv"
	"strings"
	"sync"
)

// DefaultAudioCommand plays a URL with mpv without opening a window.
var DefaultAudioCommand = []string{"mpv", "--no-video", "--no-terminal", "--volume={volume}", "{url}"}

// Audio plays one URL at a time through an external player process.
type Audio struct {
	command []string

	mu     sync.Mutex
	proc   *exec.Cmd
	media  string
	volume float64
	muted  bool
}

// AudioStatus is the JSON representation of the player.
type AudioStatus struct {
	State  string  `json:"state"` // "playing" or "idle"
	Media  string  `json:"media"`
	Volume float64 `json:"volume"`
	Muted  bool    `json:"muted"`
}

// NewAudio creates a player. An empty command uses DefaultAudioCommand.
func NewAudio(command []string, volume float64) *Audio {
	if len(command) == 0 {
		command = DefaultAudioCommand
	}
	return &Audio{command: command, volume: clamp01(volume)}
}

// Status returns a snapshot of the player state.
func (a *Audio) Status() AudioStatus {
	a.mu.Lock()
	defer a.mu.Unlock()
	s := AudioStatus{State: "idle", Volume: a.volume, Muted: a.muted}
	if a.proc != nil {
		s.State, s.Media = "playing", a.media
	}
	return s
}

// Play stops anything playing and starts playing u.
func (a *Audio) Play(u string) error {
	a.mu.Lock()
	a.stopLocked()
	vol := a.volume
	if a.muted {
		vol = 0
	}
	args := make([]string, len(a.command))
	for i, arg := range a.command {
		arg = strings.ReplaceAll(arg, "{url}", u)
		arg = strings.ReplaceAll(arg, "{volume}", strconv.Itoa(int(vol*100+0.5)))
		args[i] = arg
	}
	cmd := exec.Command(args[0], args[1:]...) // #nosec G204 -- command comes from the local config file
	if err := cmd.Start(); err != nil {
		a.mu.Unlock()
		return fmt.Errorf("start %s: %w", args[0], err)
	}
	a.proc, a.media = cmd, u
	a.mu.Unlock()

	go func() {
		if err := cmd.Wait(); err != nil {
			log.Printf("audio player exited: %v", err)
		}
		a.mu.Lock()
		if a.proc == cmd {
			a.proc, a.media = nil, ""
		}
		a.mu.Unlock()
	}()
	return nil
}

// Stop stops playback.
func (a *Audio) Stop() {
	a.mu.Lock()
	a.stopLocked()
	a.mu.Unlock()
}

func (a *Audio) stopLocked() {
	if a.proc != nil {
		_ = a.proc.Process.Kill()
		a.proc, a.media = nil, ""
	}
}

// SetVolume sets volume and/or mute; nil leaves a value unchanged. Takes
// effect from the next Play.
func (a *Audio) SetVolume(volume *float64, muted *bool) {
	a.mu.Lock()
	if volume != nil {
		a.volume = clamp01(*volume)
	}
	if muted != nil {
		a.muted = *muted
	}
	a.mu.Unlock()
}

func clamp01(v float64) float64 {
	return min(max(v, 0), 1)
}
