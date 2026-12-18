package prober

import (
	"context"
	"daed-next/internal/model"
	"net/netip"
	"syscall"
	"testing"
)

func TestEntryMarkError(t *testing.T) {
	for _, tc := range []struct {
		comm string
		err  error
		want error
	}{
		{"daestudio-probe\n", nil, nil},
		{"daestudio-probe\n", syscall.EPERM, nil},
		{"daestudio-probe\n", syscall.EACCES, nil},
		{"daestudio-probe\n", syscall.EINVAL, syscall.EINVAL},
		{"daestudio\n", syscall.EPERM, syscall.EPERM},
		{"", syscall.EACCES, syscall.EACCES},
	} {
		if got := entryMarkError(tc.err, tc.comm); got != tc.want {
			t.Errorf("comm=%q err=%v: got %v, want %v", tc.comm, tc.err, got, tc.want)
		}
	}
}

func TestEntryIPs(t *testing.T) {
	ctx := context.Background()
	const host = "probe.invalid"
	resolved := resolveBatch(ctx, []model.Node{{Address: "1.1.1.1"}, {Address: "1.1.1.1"}})
	if len(resolved) != 1 || len(resolved["1.1.1.1"]) != 1 {
		t.Fatal("duplicate literal resolution")
	}
	resolved[host] = []netip.Addr{netip.MustParseAddr("1.1.1.1"), netip.MustParseAddr("8.8.8.8")}
	if ips, err := entryIPs(ctx, host, resolved); err != nil || len(ips) != 2 {
		t.Fatal("lost public addresses")
	}
	resolved[host] = append(resolved[host], netip.MustParseAddr("::ffff:127.0.0.1"))
	if _, err := entryIPs(ctx, host, resolved); err == nil {
		t.Fatal("accepted private address")
	}
}
