# say-clip: read the Windows clipboard aloud, fully local (Piper). WSL only.
#
# Hotkey: not nix-managed, it is a Windows shortcut. `say-clip-hotkey` (dotfiles,
# bashScripts) creates it and bootstrap.sh runs it on WSL. Default Ctrl+Alt+R.
{
  lib,
  writeShellApplication,
  writeShellScript,
  fetchurl,
  linkFarm,
  piper-tts,
  pulseaudio,
  python3,
  xclip,
}:

let
  # The voice: CC0. Add another entry (name -> [model hash, config hash]) to offer more.
  voiceHashes = {
    mike = [
      "sha256-aHaGbj363H8ES8Xk+6wWxHtaHnnq7ATjuwwsbp2oqFc="
      "sha256-jG4EBmepFiRQHkswxGDvOJrTyZUWR4jIndlSIVHsvEw="
    ];
  };

  base = "https://huggingface.co/rhasspy/piper-voices/resolve/a71e68ee0ba811eb9dccd018bcc7c824aaf3ac3e/en/en_US";

  fetch =
    voice: ext: hash:
    fetchurl {
      url = "${base}/${voice}/medium/en_US-${voice}-medium.${ext}";
      inherit hash;
    };

  # piper expects <model>.onnx.json next to <model>.onnx
  voices = linkFarm "piper-voices" (
    lib.concatMapAttrs (voice: hashes: {
      "${voice}.onnx" = fetch voice "onnx" (builtins.elemAt hashes 0);
      "${voice}.onnx.json" = fetch voice "onnx.json" (builtins.elemAt hashes 1);
    }) voiceHashes
  );

  serverPython = python3.withPackages (ps: [ (ps.toPythonModule piper-tts) ]);
in

writeShellApplication {
  name = "say-clip";
  # long-running process with the voice loaded, run as a user service
  passthru.server = writeShellScript "say-clip-server" ''
    export SAY_CLIP_VOICES=${voices}
    exec ${serverPython}/bin/python3 ${./serve.py}
  '';
  runtimeInputs = [
    piper-tts
    pulseaudio # paplay, talks to WSLg's audio server
    xclip # reads the Windows clipboard through WSLg
  ];
  text = ''
    export SAY_CLIP_VOICES=${voices}
    exec ${python3}/bin/python3 ${./say_clip.py} "$@"
  '';
}
