# Building Prism Desktop

## Windows

```bash
python build_exe.py
```

This runs PyInstaller and outputs a single-file executable to `dist/`. To build the installer, open `setup.iss` with [Inno Setup](https://jrsoftware.org/isdl.php) and compile.

## Linux (AppImage)

1. Download `appimagetool-x86_64.AppImage` from the [appimagetool releases](https://github.com/AppImage/appimagetool/releases) and place it in the project root.
2. Run the build script:
```bash
python3 build_linux.py
```

This builds the binary, creates an AppDir, and packages it into an AppImage.

## macOS (.app, .dmg, .zip)

1. Install dependencies:
```bash
pip install -r requirements.txt pyinstaller
```
2. Run the macOS build script:
```bash
python3 build_macos.py
```

This compiles `PrismDesktop.app` (supporting both Intel and Apple Silicon M-series Macs), applies an ad-hoc cryptographic signature, and generates `.dmg` and `.zip` releases in `dist/`.

> **Gatekeeper / First Launch Note**: On modern macOS, remove the quarantine attribute after copying to `/Applications`:
> ```bash
> xattr -cr /Applications/PrismDesktop.app
> ```
> or right-click (Control-click) `PrismDesktop.app` and choose **Open**.
>
> **Global Shortcuts**: Grant Accessibility permissions in **System Settings → Privacy & Security → Accessibility**.
