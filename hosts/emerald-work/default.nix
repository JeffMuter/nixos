# Windows / WSL machine.
{ inputs, pkgs, ... }:
let
  say-clip = pkgs.callPackage ../../pkgs/say-clip { };
in
{
  imports = [ inputs.nixos-wsl.nixosModules.default ];

  # Release this machine was first installed with - never bump it.
  system.stateVersion = "24.11";

  wsl.enable = true;
  wsl.defaultUser = "emerald";

  # say-clip: read the Windows clipboard aloud (Ctrl+Alt+R, see pkgs/say-clip)
  environment.systemPackages = [ say-clip ];
  systemd.user.services.say-clip = {
    description = "Piper voice kept loaded for say-clip";
    wantedBy = [ "default.target" ];
    serviceConfig = {
      ExecStart = say-clip.server;
      Restart = "on-failure";
    };
  };

  # Tailscale client (reach the Ubuntu homelab) running inside WSL itself.
  services.tailscale = {
    enable = true;
    useRoutingFeatures = "client";
  };

  # WSLg's X server socket (/tmp/.X11-unix/X0) exists but DISPLAY isn't exported,
  # so GUI apps (chromium for pi's browser-tools) had nowhere to draw.
  environment.sessionVariables.DISPLAY = ":0";
}
