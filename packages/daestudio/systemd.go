package daemon

import (
	"fmt"
	"time"
)

func (m *Manager) unitAction(verb string) error {
	if _, err := runCommand(85*time.Second, "systemctl", "--no-ask-password", verb, "dae.service"); err != nil {
		return fmt.Errorf("systemctl %s dae.service: %w", verb, err)
	}
	if pid := detectDaePID(); pid > 0 {
		m.recordRunning(pid)
	}
	return nil
}

func (m *Manager) startCurrentConfig() error               { return m.unitAction("start") }
func (m *Manager) Stop() error                             { return m.unitAction("stop") }
func (m *Manager) reloadCurrentConfig(_ int, _ bool) error { return m.unitAction("reload") }
