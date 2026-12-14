// Without an explicit target, electron-builder packages for the build host.
exports.beforePack = function beforePack({ electronPlatformName }) {
  if (electronPlatformName !== "win32" && electronPlatformName !== "darwin") {
    throw new Error("LSE Terminal installers are available for Windows and macOS only.");
  }
};
