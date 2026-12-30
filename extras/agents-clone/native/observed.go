// Built into the local Omarchy Agents usage package via a Go build overlay.
package usage

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
	"unicode/utf16"
)

// Set at build time, not inferred from whichever journal is present.
var observedSeries string

type observedSource struct {
	Profile string
	Counts  [4]int64
	Days    map[string][4]int64
}

type observedDays map[string]observedSource

// canonical_feed.digest uses compact, ASCII-escaped Python JSON. Hash the
// exact unnormalised key first, then the canonical route as the journal does.
func observedDigest(fields ...string) string {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(fields); err != nil {
		return ""
	}
	var ascii strings.Builder
	for _, r := range strings.TrimSuffix(buf.String(), "\n") {
		switch {
		case r < 0x7f:
			ascii.WriteRune(r)
		case r <= 0xffff:
			fmt.Fprintf(&ascii, "\\u%04x", r)
		default:
			hi, lo := utf16.EncodeRune(r)
			fmt.Fprintf(&ascii, "\\u%04x\\u%04x", hi, lo)
		}
	}
	return fmt.Sprintf("%x", sha256.Sum256([]byte(ascii.String())))
}

func observedKey(k hermesUsageKey) string {
	provider := k.provider
	if provider == "xai-oauth" {
		provider = "xai"
	}
	key := observedDigest(k.sid, k.model, k.provider, k.url, k.mode, k.task)
	return observedDigest(key, "canonical-route", provider, "", "", "")
}

func observedProfile(path string) string {
	root := filepath.Join(homeDir(), ".hermes")
	if path == filepath.Join(root, "state.db") {
		return "default"
	}
	if filepath.Dir(filepath.Dir(path)) == filepath.Join(root, "profiles") {
		return filepath.Base(filepath.Dir(path))
	}
	return ""
}

// Read once per shared scan, never per provider. Neither the identity map
// nor the individual day cells go into the scan cache or sync publication.
func observedReader() func() observedDays {
	return sync.OnceValue(func() observedDays {
		exe, err := os.Executable()
		if err != nil || observedSeries == "" {
			return nil
		}
		state := filepath.Join(StateHome(), "omarchy/hermes-token-accounting/successor/state.json")
		ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
		defer cancel()
		cmd := exec.CommandContext(ctx, "/usr/bin/python3", "-IB", filepath.Join(filepath.Dir(exe), "observed.py"), state, observedSeries)
		data, err := cmd.Output()
		var days observedDays
		if err != nil || json.Unmarshal(data, &days) != nil {
			Warn("Hermes measured days unavailable; retaining native recorded usage")
			return nil
		}
		return days
	})
}

// Called only for the winning detail row, after native session reconciliation
// has consumed its full counts. Never date a session balance or an untrusted
// timestamp. A same-day group already belongs entirely to the native reader.
func chargeMeasured(c hermesCharge, path string, read func() observedDays, charge func(hermesCharge)) {
	if c.day != "" || c.firstDay == "" || c.lastDay <= c.firstDay || c.owner == "" {
		charge(c)
		return
	}
	s, ok := read()[observedKey(c.hermesUsageKey)]
	if !ok || s.Profile != observedProfile(path) {
		charge(c)
		return
	}
	// The minute observer can lag the native scan. Allocate only a measured
	// subset of each field. Refuse a regression or overdraw before charging.
	remaining := s.Counts
	for i, v := range remaining {
		if v < 0 || v > c.counts[i] {
			charge(c)
			return
		}
	}
	for day, counts := range s.Days {
		if day < c.firstDay || day > c.lastDay {
			continue
		}
		for i, v := range counts {
			if v < 0 || v > remaining[i] {
				charge(c)
				return
			}
			remaining[i] -= v
		}
	}
	for day, counts := range s.Days {
		if day >= c.firstDay && day <= c.lastDay {
			part := c
			part.day, part.counts = day, counts
			charge(part)
		}
	}
	for i, v := range s.Counts {
		c.counts[i] -= v - remaining[i]
	}
	charge(c)
}
