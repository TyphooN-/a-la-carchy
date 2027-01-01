#!/usr/bin/env python3
"""Exercise the Codex overlay on synthetic cached subscriptions, offline only."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile

NATIVE = Path(__file__).resolve().parents[1] / 'extras/agents-clone/native'
sys.path.insert(0, str(NATIVE))
import stage

TEST = r'''package usage

import (
    "bytes"
    "crypto/sha256"
    "encoding/base64"
    "encoding/json"
    "fmt"
    "os"
    "path/filepath"
    "strings"
    "testing"
    "unicode/utf16"
)

func TestManagedCodexDisplay(t *testing.T) {
    home := setupIsolatedHome(t)
    t.Setenv("PATH", home) // No client or login command can run.
    t.Setenv("CODEX_ACCESS_TOKEN", "")
    write := func(path string, data any) {
        buf, err := json.Marshal(data)
        if err != nil { t.Fatal(err) }
        if err = os.MkdirAll(filepath.Dir(path),0700); err != nil { t.Fatal(err) }
        if err = os.WriteFile(path,buf,0600); err != nil { t.Fatal(err) }
    }
    seed := func(dir, subject, workspace, plan string) {
        claims,_ := json.Marshal(map[string]any{"sub":subject,"https://api.openai.com/auth":map[string]any{
            "chatgpt_account_id":workspace,"chatgpt_user_id":"member-test"}})
        write(filepath.Join(dir,"auth.json"), map[string]any{"tokens":map[string]any{
            "account_id":"test-workspace","id_token":"fixture."+base64.RawURLEncoding.EncodeToString(claims)+".fixture"}})
        cache,err := NewLimitsCache("codex","limits",dir,"test-workspace\nmember-test")
        if err != nil { t.Fatal(err) }
        cache.Save([]map[string]any{{"label":"5h window","percent":0.25}},false,map[string]any{"tierLabel":plan})
    }
    collect := func() map[string]any {
        r,err := Collect("codex",CollectOptions{LimitsOnly:true})
        if err!=nil { t.Fatal(err) }
        data,_ := json.Marshal(r)
        for _, raw := range []string{"test-workspace","auth0|","member-test","fixture.","id_token"} {
            if bytes.Contains(data,[]byte(raw)) { t.Fatal("non-display metadata leaked") }
        }
        return r
    }
    dir := filepath.Join(home,".codex")
    t.Run("standalone",func(t *testing.T){
        seed(dir,"auth0|member-α","test-workspace","Business")
        r:=collect()
        if r["tierLabel"]!="Business" || len(sliceOfMaps(r["limits"]))!=1 { t.Fatal("missing native subscription") }
        if r["principalId"]!="__FIRST__" { t.Fatal("missing or incorrect standalone workspace+subject digest") }
    })
    t.Run("unbound",func(t *testing.T){
        for _, claim := range [][2]string{{"", "test-workspace"},{"wrong user", "test-workspace"},{"subject", "different"},{"subject", ""}} {
            seed(dir,claim[0],claim[1],"Plus")
            r:=collect()
            if r["tierLabel"]!="Plus" || Str(r["principalId"])!="" { t.Fatal("invalid claim changed native plan or matched") }
        }
    })
    t.Run("independentAccounts",func(t *testing.T){
        other:=filepath.Join(home,"other")
        seed(dir,"auth0|member-α","test-workspace","Business")
        seed(other,"auth0|member-b","test-workspace","Business Premium")
        write(filepath.Join(StateHome(),"omarchy","agents","accounts","codex.json"),map[string]any{
            "active":"right", "accounts":[]map[string]any{{"id":"left","home":dir,"primary":true},{"id":"right","home":other}}})
        r:=collect(); rows:=sliceOfMaps(r["accounts"])
        if len(rows)!=2 || rows[0]["plan"]!="Business" || rows[1]["plan"]!="Business Premium" { t.Fatal("native account plans lost") }
        if rows[0]["principalId"]!="__FIRST__" || rows[1]["principalId"]!="__SECOND__" || r["principalId"]!="__SECOND__" {
            t.Fatal("individual and active display identities must follow their own subscription")
        }
    })
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--stock', action='store_true', help='negative control: omit the Codex overlay')
    args = parser.parse_args()
    module = args.source.resolve() / 'cmd/omarchy-agents'
    # Share the exact JSON digest helper without needing the unrelated Hermes overlay.
    observed = (NATIVE / 'observed.go').read_text()
    digest = observed[observed.index('func observedDigest('):observed.index('func observedKey(')]
    test = TEST + '\n' + digest
    for key, subject in [('__FIRST__', 'auth0|member-α'), ('__SECOND__', 'auth0|member-b')]:
        pair = json.dumps(['test-workspace', subject], separators=(',', ':')).encode()
        test = test.replace(key, hashlib.sha256(pair).hexdigest())
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        test_file = scratch / 'display_test.go'
        test_file.write_text(test)
        files = {str(module / 'usage/display_test.go'): str(test_file)}
        if not args.stock:
            files.update(stage.codex_overlay(module, scratch))
        overlay = scratch / 'overlay.json'
        overlay.write_text(json.dumps({'Replace': files}))
        env = dict(os.environ, GOPROXY='off', GOTOOLCHAIN='local', GOENV='off', GOWORK='off', CGO_ENABLED='0')
        return subprocess.run(['go', 'test', '-overlay', str(overlay), '-buildvcs=false', '-count=1',
                               '-v', '-run', '^TestManagedCodexDisplay$', './usage'], cwd=module, env=env).returncode


if __name__ == '__main__':
    sys.exit(main())
