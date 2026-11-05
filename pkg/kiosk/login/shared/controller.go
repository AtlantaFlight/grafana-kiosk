package shared

import "context"

// Command is an action executed against a running browser session. ctx is the
// chromedp task context of that session.
type Command func(ctx context.Context) error

// Controller lets an external component (the control API) drive a running
// kiosk session and observe what it is showing.
type Controller interface {
	// Commands delivers actions to run inside the session's message loop.
	Commands() <-chan Command
	// SetOnline reports whether the session's message loop is running.
	SetOnline(online bool)
	// ObserveURL reports a URL the main frame navigated to.
	ObserveURL(url string)
}

type controllerKey struct{}

// WithController attaches c to ctx. Browser contexts derived from ctx inherit it.
func WithController(ctx context.Context, c Controller) context.Context {
	return context.WithValue(ctx, controllerKey{}, c)
}

// ControllerFrom returns the Controller attached to ctx, or nil.
func ControllerFrom(ctx context.Context) Controller {
	c, _ := ctx.Value(controllerKey{}).(Controller)
	return c
}
