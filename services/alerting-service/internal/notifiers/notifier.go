package notifiers

import (
	"context"

	"github.com/crypto-risk/alerting-service/internal/models"
)

type Notifier interface {
	Send(ctx context.Context, alert models.Alert) error
	Name() string
}

type NotifierRegistry struct {
	notifiers []Notifier
}

func NewNotifierRegistry() *NotifierRegistry {
	return &NotifierRegistry{notifiers: make([]Notifier, 0)}
}

func (r *NotifierRegistry) Register(n Notifier) {
	r.notifiers = append(r.notifiers, n)
}

func (r *NotifierRegistry) SendAll(ctx context.Context, alert models.Alert) []error {
	var errs []error
	for _, n := range r.notifiers {
		if err := n.Send(ctx, alert); err != nil {
			errs = append(errs, err)
		}
	}
	return errs
}

func (r *NotifierRegistry) GetNotifiers() []Notifier {
	return r.notifiers
}

// BaseNotifier provides common functionality
type BaseNotifier struct {
	name     string
	enabled  bool
	severity []string // only send for these severities
}

func NewBaseNotifier(name string, enabled bool, severity []string) BaseNotifier {
	if len(severity) == 0 {
		severity = []string{"info", "warning", "critical"}
	}
	return BaseNotifier{
		name:     name,
		enabled:  enabled,
		severity: severity,
	}
}

func (b *BaseNotifier) Name() string {
	return b.name
}

func (b *BaseNotifier) IsEnabled() bool {
	return b.enabled
}

func (b *BaseNotifier) ShouldSend(severity string) bool {
	for _, s := range b.severity {
		if s == severity {
			return true
		}
	}
	return false
}

func (b *BaseNotifier) Send(ctx context.Context, alert models.Alert) error {
	if !b.enabled || !b.ShouldSend(alert.Severity) {
		return nil
	}
	return b.send(ctx, alert)
}

// send is implemented by concrete notifiers
func (b *BaseNotifier) send(ctx context.Context, alert models.Alert) error {
	return nil
}