{lib, modulesPath, ...}: {
  imports = [(modulesPath + "/profiles/qemu-guest.nix")];

  nixpkgs.hostPlatform = lib.mkDefault "x86_64-linux";
  boot.initrd.availableKernelModules = ["virtio_pci" "virtio_blk"];
  boot.loader = {
    efi = {
      canTouchEfiVariables = true;
      efiSysMountPoint = "/boot/efi";
    };
    grub = {
      enable = true;
      device = "nodev";
      efiSupport = true;
      configurationLimit = 3;
    };
  };

  fileSystems."/" = {
    device = "/dev/disk/by-uuid/1f64a6ad-13f5-472d-8cdd-51a693070314";
    fsType = "ext4";
  };
  fileSystems."/boot/efi" = {
    device = "/dev/disk/by-uuid/B108-5F4C";
    fsType = "vfat";
    options = ["umask=0077"];
  };

  swapDevices = [{device = "/swap.img"; size = 2717;}];
}
