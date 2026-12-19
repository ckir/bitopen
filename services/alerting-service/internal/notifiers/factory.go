package notifiers

import (
	"github.com/crypto-risk/alerting-service/internal/models"
)

// BuildNotifiers creates notifiers from configuration
func BuildNotifiers(config models.NotifierConfig) []Notifier {
	var notifiers []Notifier

	if config.Slack.Enabled {
		notifiers = append(notifiers, NewSlackNotifier(config.Slack))
	}

	if config.Email.Enabled {
		notifiers = append(notifiers, NewEmailNotifier(config.Email))
	}

	if config.PagerDuty.Enabled {
		notifiers = append(notifiers, NewPagerDutyNotifier(config.PagerDuty))
	}

	if config.Telegram.Enabled {
		notifiers = append(notifiers, NewTelegramNotifier(config.Telegram))
	}

	if config.Webhook.Enabled {
		notifiers = append(notifiers, NewWebhookNotifier(config.Webhook))
	}

	return notifiers
}