package control

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"os"
	"strings"
)

// Hub groups a device's displays and audio player behind one HTTP API.
type Hub struct {
	ID       string
	Name     string
	Version  string
	Displays []*Display
	Audio    *Audio // nil when audio is disabled
	Token    string
}

// Status is the JSON document returned by GET /api/status.
type Status struct {
	ID       string          `json:"id"`
	Name     string          `json:"name"`
	Version  string          `json:"version"`
	Displays []DisplayStatus `json:"displays"`
	Audio    *AudioStatus    `json:"audio"`
}

// Status returns a snapshot of the whole device.
func (h *Hub) Status() Status {
	s := Status{ID: h.ID, Name: h.Name, Version: h.Version, Displays: []DisplayStatus{}}
	for _, d := range h.Displays {
		s.Displays = append(s.Displays, d.Status())
	}
	if h.Audio != nil {
		a := h.Audio.Status()
		s.Audio = &a
	}
	return s
}

func (h *Hub) display(id string) *Display {
	for _, d := range h.Displays {
		if d.ID == id {
			return d
		}
	}
	return nil
}

// Handler returns the HTTP API.
func (h *Hub) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("ok"))
	})

	api := http.NewServeMux()
	api.HandleFunc("GET /api/status", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, h.Status())
	})

	api.HandleFunc("POST /api/displays/{id}/navigate", func(w http.ResponseWriter, r *http.Request) {
		d := h.display(r.PathValue("id"))
		if d == nil {
			writeError(w, http.StatusNotFound, "unknown display")
			return
		}
		body := struct {
			URL    string `json:"url"`
			Preset string `json:"preset"`
			Kiosk  *bool  `json:"kiosk"`
		}{}
		if !readJSON(w, r, &body) {
			return
		}
		var err error
		switch {
		case body.Preset != "":
			err = d.ShowPreset(body.Preset)
		case body.URL != "":
			err = d.ShowURL(body.URL, body.Kiosk == nil || *body.Kiosk)
		default:
			err = errors.New("url or preset is required")
		}
		if err != nil {
			writeError(w, http.StatusBadRequest, err.Error())
			return
		}
		writeJSON(w, http.StatusOK, d.Status())
	})

	api.HandleFunc("POST /api/displays/{id}/reload", func(w http.ResponseWriter, r *http.Request) {
		d := h.display(r.PathValue("id"))
		if d == nil {
			writeError(w, http.StatusNotFound, "unknown display")
			return
		}
		d.Reload()
		writeJSON(w, http.StatusOK, d.Status())
	})

	flash := func(w http.ResponseWriter, r *http.Request, displays []*Display) {
		var o FlashOptions
		if !readJSON(w, r, &o) {
			return
		}
		if err := o.Normalize(); err != nil {
			writeError(w, http.StatusBadRequest, err.Error())
			return
		}
		for _, d := range displays {
			d.Flash(o)
		}
		writeJSON(w, http.StatusOK, o)
	}
	api.HandleFunc("POST /api/flash", func(w http.ResponseWriter, r *http.Request) {
		flash(w, r, h.Displays)
	})
	api.HandleFunc("POST /api/displays/{id}/flash", func(w http.ResponseWriter, r *http.Request) {
		d := h.display(r.PathValue("id"))
		if d == nil {
			writeError(w, http.StatusNotFound, "unknown display")
			return
		}
		flash(w, r, []*Display{d})
	})

	audio := func(f http.HandlerFunc) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			if h.Audio == nil {
				writeError(w, http.StatusNotFound, "audio is disabled")
				return
			}
			f(w, r)
		}
	}
	api.HandleFunc("POST /api/audio/play", audio(func(w http.ResponseWriter, r *http.Request) {
		body := struct {
			URL    string   `json:"url"`
			Volume *float64 `json:"volume"`
		}{}
		if !readJSON(w, r, &body) {
			return
		}
		if !strings.HasPrefix(body.URL, "http://") && !strings.HasPrefix(body.URL, "https://") {
			writeError(w, http.StatusBadRequest, "url must be http(s)")
			return
		}
		if body.Volume != nil {
			h.Audio.SetVolume(body.Volume, nil)
		}
		if err := h.Audio.Play(body.URL); err != nil {
			writeError(w, http.StatusInternalServerError, err.Error())
			return
		}
		writeJSON(w, http.StatusOK, h.Audio.Status())
	}))
	api.HandleFunc("POST /api/audio/stop", audio(func(w http.ResponseWriter, _ *http.Request) {
		h.Audio.Stop()
		writeJSON(w, http.StatusOK, h.Audio.Status())
	}))
	api.HandleFunc("POST /api/audio/volume", audio(func(w http.ResponseWriter, r *http.Request) {
		body := struct {
			Volume *float64 `json:"volume"`
			Muted  *bool    `json:"muted"`
		}{}
		if !readJSON(w, r, &body) {
			return
		}
		h.Audio.SetVolume(body.Volume, body.Muted)
		writeJSON(w, http.StatusOK, h.Audio.Status())
	}))

	mux.Handle("/api/", h.requireToken(api))
	return mux
}

func (h *Hub) requireToken(next http.Handler) http.Handler {
	want := []byte("Bearer " + h.Token)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if subtle.ConstantTimeCompare([]byte(r.Header.Get("Authorization")), want) != 1 {
			writeError(w, http.StatusUnauthorized, "invalid token")
			return
		}
		next.ServeHTTP(w, r)
	})
}

func readJSON(w http.ResponseWriter, r *http.Request, v any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, 64<<10)
	if err := json.NewDecoder(r.Body).Decode(v); err != nil {
		writeError(w, http.StatusBadRequest, "invalid JSON: "+err.Error())
		return false
	}
	return true
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	if err := json.NewEncoder(w).Encode(v); err != nil {
		log.Printf("control: write response: %v", err)
	}
}

func writeError(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]string{"error": msg})
}

// DeviceID returns a stable id derived from /etc/machine-id, falling back to
// the hostname.
func DeviceID() string {
	b, err := os.ReadFile("/etc/machine-id")
	if err != nil || len(strings.TrimSpace(string(b))) == 0 {
		host, _ := os.Hostname()
		b = []byte(host)
	}
	sum := sha256.Sum256([]byte(strings.TrimSpace(string(b))))
	return hex.EncodeToString(sum[:])[:16]
}
