package notifiers

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/wneessen/go-mail"

	"github.com/crypto-risk/alerting-service/internal/models"
)

type EmailNotifier struct {
	BaseNotifier
	config models.EmailConfig
}

func NewEmailNotifier(config models.EmailConfig) *EmailNotifier {
	base := NewBaseNotifier("email", config.Enabled, []string{"warning", "critical"})
	return &EmailNotifier{
		BaseNotifier: base,
		config:       config,
	}
}

func (e *EmailNotifier) send(ctx context.Context, alert models.Alert) error {
	if len(e.config.To) == 0 {
		return fmt.Errorf("no email recipients configured")
	}

	// Create email message
	msg := mail.NewMsg()
	if err := msg.From(e.config.From); err != nil {
		return fmt.Errorf("failed to set from address: %w", err)
	}
	if err := msg.To(e.config.To...); err != nil {
		return fmt.Errorf("failed to set to addresses: %w", err)
	}

	subject := fmt.Sprintf("[CryptoRisk %s] %s", strings.ToUpper(alert.Severity), alert.Rule)
	msg.Subject(subject)

	// Build HTML body
	body := e.buildHTMLBody(alert)
	msg.SetBodyString(mail.TypeTextHTML, body)

	// Also set plain text alternative
	textBody := e.buildTextBody(alert)
	msg.AddAlternativeString(mail.TypeTextPlain, textBody)

	// Configure SMTP client - host is first argument
	opts := []mail.Option{
		mail.WithPort(e.config.SMTPPort),
		mail.WithUsername(e.config.Username),
		mail.WithPassword(e.config.Password),
		mail.WithSMTPAuth(mail.SMTPAuthPlain),
	}
	if e.config.UseTLS {
		opts = append(opts, mail.WithTLSPortPolicy(mail.TLSMandatory))
	}

	client, err := mail.NewClient(e.config.SMTPHost, opts...)
	if err != nil {
		return fmt.Errorf("failed to create mail client: %w", err)
	}

	// Send with context
	sendErr := make(chan error, 1)
	go func() {
		sendErr <- client.DialAndSend(msg)
	}()

	select {
	case err := <-sendErr:
		return err
	case <-ctx.Done():
		return ctx.Err()
	}
}

func (e *EmailNotifier) buildTextBody(alert models.Alert) string {
	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Alert: %s\n", alert.Rule))
	sb.WriteString(fmt.Sprintf("Severity: %s\n", strings.ToUpper(alert.Severity)))
	sb.WriteString(fmt.Sprintf("Time: %s\n", alert.Timestamp.Format(time.RFC3339)))
	sb.WriteString(fmt.Sprintf("Message: %s\n\n", alert.Message))
	sb.WriteString("Signal Details:\n")
	sb.WriteString(fmt.Sprintf("  Curve: %s\n", alert.Signal.Curve))
	sb.WriteString(fmt.Sprintf("  Break Probability (1Y): %.4f\n", alert.Signal.BreakProb1Y))
	sb.WriteString(fmt.Sprintf("  Break Probability (5Y): %.4f\n", alert.Signal.BreakProb5Y))
	sb.WriteString(fmt.Sprintf("  Expected Constant: %.2f\n", alert.Signal.ExpectedConstant))
	sb.WriteString(fmt.Sprintf("  Confidence: %.2f\n", alert.Signal.Confidence))
	sb.WriteString(fmt.Sprintf("  Model Version: %s\n", alert.Signal.ModelVersion))
	if len(alert.Signal.EvidenceIDs) > 0 {
		sb.WriteString("  Evidence IDs:\n")
		for _, id := range alert.Signal.EvidenceIDs {
			sb.WriteString(fmt.Sprintf("    - %s\n", id))
		}
	}
	return sb.String()
}

func (e *EmailNotifier) buildHTMLBody(alert models.Alert) string {
	severityColor := "#28a745" // green
	switch alert.Severity {
	case "warning":
		severityColor = "#ffc107"
	case "critical":
		severityColor = "#dc3545"
	}

	return fmt.Sprintf(`
<!DOCTYPE html>
<html>
<head>
    <style>
        body { font-family: Arial, sans-serif; line-height: 1.6; color: #333; }
        .container { max-width: 600px; margin: 0 auto; padding: 20px; }
        .header { background-color: %s; color: white; padding: 15px; border-radius: 5px 5px 0 0; }
        .content { background-color: #f8f9fa; padding: 20px; border-radius: 0 0 5px 5px; }
        .field { margin-bottom: 10px; }
        .label { font-weight: bold; color: #555; }
        .value { color: #333; }
        .evidence { background-color: #fff; padding: 10px; border-radius: 3px; margin-top: 10px; }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h2>CryptoRisk Alert: %s</h2>
            <p>Severity: <strong>%s</strong> | Rule: <strong>%s</strong></p>
        </div>
        <div class="content">
            <p>%s</p>
            <h3>Signal Details</h3>
            <div class="field"><span class="label">Curve:</span> <span class="value">%s</span></div>
            <div class="field"><span class="label">Break Probability (1Y):</span> <span class="value">%.4f</span></div>
            <div class="field"><span class="label">Break Probability (5Y):</span> <span class="value">%.4f</span></div>
            <div class="field"><span class="label">Expected Constant:</span> <span class="value">%.2f</span></div>
            <div class="field"><span class="label">Confidence:</span> <span class="value">%.2f</span></div>
            <div class="field"><span class="label">Model Version:</span> <span class="value">%s</span></div>
            %s
        </div>
    </div>
</body>
</html>
	`,
		severityColor,
		alert.Rule,
		strings.ToUpper(alert.Severity),
		alert.Rule,
		alert.Message,
		alert.Signal.Curve,
		alert.Signal.BreakProb1Y,
		alert.Signal.BreakProb5Y,
		alert.Signal.ExpectedConstant,
		alert.Signal.Confidence,
		alert.Signal.ModelVersion,
		e.evidenceHTML(alert.Signal.EvidenceIDs),
	)
}

func (e *EmailNotifier) evidenceHTML(ids []string) string {
	if len(ids) == 0 {
		return ""
	}
	var sb strings.Builder
	sb.WriteString("<div class='evidence'><span class='label'>Evidence IDs:</span><ul>")
	for _, id := range ids {
		sb.WriteString(fmt.Sprintf("<li>%s</li>", id))
	}
	sb.WriteString("</ul></div>")
	return sb.String()
}