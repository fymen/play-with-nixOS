// Initialize once. Subsequent starts leave panel edits and credentials intact.
package main

import (
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"daed-next/internal/compiler"
	"daed-next/internal/model"
	"daed-next/internal/subparser"
)

func check(err error) {
	if err != nil {
		panic(err)
	}
}
func read(path string) string {
	data, err := os.ReadFile(path)
	check(err)
	return strings.TrimSpace(string(data))
}
func save(path string, body []byte) {
	tmp, err := os.CreateTemp(".", ".seed-*")
	check(err)
	defer os.Remove(tmp.Name())
	_, err = tmp.Write(body)
	check(err)
	check(tmp.Close())
	check(os.Rename(tmp.Name(), path))
}
func main() {
	if _, err := os.Stat("state.json"); err == nil {
		return
	} else if !os.IsNotExist(err) {
		check(err)
	}
	dir := os.Getenv("CREDENTIALS_DIRECTORY")
	raw, err := base64.StdEncoding.DecodeString(read(filepath.Join(dir, "us")))
	check(err)
	uri := strings.TrimSpace(string(raw))
	n, ok := subparser.ParseNodeURI(uri, "", "", 1)
	if !ok || strings.ContainsAny(uri, "\r\n") || n.Protocol != "anytls" || !strings.Contains(n.Name, "United States丨03") {
		panic("expected a single US 03 node")
	}
	n.Tag = "us03"
	n.Region = "US"
	password := read(filepath.Join(dir, "password"))
	if len(password) < 20 {
		panic("panel password too short")
	}
	salt := make([]byte, 16)
	_, err = rand.Read(salt)
	check(err)
	hash, err := pbkdf2.Key(sha256.New, password, salt, 600000, 32)
	check(err)
	state := model.AppState{
		Version: "1.0.0", Revision: rand.Text(), IPv6Proxy: true,
		GeoData:       model.DefaultGeoDataConfig(),
		Auth:          model.AuthConfig{Enabled: true, Username: "oscar", PasswordHash: fmt.Sprintf("pbkdf2-sha256$600000$%x$%x", salt, hash)},
		Subscriptions: []model.Subscription{}, Snapshots: []model.Snapshot{},
	}
	state, err = compiler.ParseConfigDAE(read(os.Args[1]), state)
	check(err)
	state.Nodes = []model.Node{n}
	state.Groups = []model.Group{{ID: "default", Name: "proxy", Enabled: true, Mode: "smart", Policy: "fixed", PinnedNodeID: n.ID, PinnedNodeTag: n.Tag}}
	state.Global.LanInterfaces = []string{}
	if len(state.DNS.Upstreams) != 3 || len(state.Routing.Rules) < 4 || state.Routing.Fallback != "direct" {
		panic("incomplete initial routing")
	}
	check(compiler.ValidateOutbounds(state))
	data, err := json.Marshal(state)
	check(err)
	save("config.dae", []byte(compiler.RenderConfig(state)))
	save("state.json", data)
}
