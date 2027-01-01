// Built into the managed usage package only. No account or token I/O.
package usage

import (
	"regexp"
	"unicode"
)

var displayWorkspace = regexp.MustCompile(`^[A-Za-z0-9_.:@-]{1,256}$`)

// Same compact ASCII JSON pair as hermes-codex-usage/collector.py:identity.
// A workspace alone can cover many members. Claims are display hints only,
// never a cache key, login choice, or evidence of billing or token ownership.
func codexDisplayPrincipal(account, workspace, subject any) string {
	w, wok := workspace.(string)
	s, sok := subject.(string)
	if !wok || account != w || !displayWorkspace.MatchString(w) || !sok || len(s) == 0 || len(s) > 1024 {
		return ""
	}
	for _, r := range s {
		if !unicode.IsGraphic(r) || unicode.IsSpace(r) || r == unicode.ReplacementChar {
			return ""
		}
	}
	return observedDigest(w, s)
}