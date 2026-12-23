let
  host = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFmMckq4Y9ndMrQQhMHo6d6qWoQ8WbMfBFSRHF633EjJ";
  # Unused legacy Tunnel token retains its original recipients.
  legacyHost = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBQG2hba8aAnAN4lf/fxB/evS3qM9Vqo1J8Dt9nn0wqM root@104-vps";
  owner = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBjK6DOt7/zGUdDUpKTf1oB37+nZp8fiIBYcGAeDxS5y oscar@laptop";
in {
  "xray.age".publicKeys = [host owner];
  "aliases.age".publicKeys = [host owner];
  "henry.age".publicKeys = [host owner];
  "tunnel-token.age".publicKeys = [legacyHost owner];
}
