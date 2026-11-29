{
  lib,
  modulesPath,
  ...
}: {
  imports = [(modulesPath + "/profiles/qemu-guest.nix")];
  nixpkgs.hostPlatform = lib.mkDefault "x86_64-linux";
  boot.initrd.availableKernelModules = ["ata_piix" "virtio_pci" "virtio_blk" "virtio_scsi" "sd_mod"];
  boot.kernelParams = ["console=ttyS0,115200n8" "net.ifnames=0"];
  boot.loader.grub = {
    enable = true;
    device = "/dev/vda";
    configurationLimit = 3;
  };
  fileSystems."/" = {
    device = "/dev/disk/by-uuid/3829960b-43f1-4d64-9bd9-2286e8c0345f";
    fsType = "ext4";
  };
  swapDevices = [{device = "/dev/disk/by-uuid/044bcde4-a3ce-4cc5-bdb2-5b71c570ba85";}];
}
