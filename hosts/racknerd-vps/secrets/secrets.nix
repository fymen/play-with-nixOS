let
  host = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAICaU12nnS7MZ6XfPx3KFNBYHpwNtzc04WgsoWskhaexJ root@DC03LA427KVM.nerdvm.com";
  owner = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBjK6DOt7/zGUdDUpKTf1oB37+nZp8fiIBYcGAeDxS5y oscar@laptop";
in {
  "xray.age".publicKeys = [host owner];
  "aliases.age".publicKeys = [host owner];
  "tsubasa.age".publicKeys = [host owner];
  "tunnel-token.age".publicKeys = [host owner];
}
