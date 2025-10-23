# PlantGo – Setup Guide Suruizzzzzzzzzzzzzzzzzzzzz goodluck guys

A cross‑platform mobile app built with Expo and React Native. Use this guide to install dependencies and run the app on another laptop or PC.

## Prerequisites

- Node.js LTS (18.x or 20.x recommended)
- npm (comes with Node) or Yarn
- Git (optional, for cloning)
- Expo tooling options
  - Option A: Expo Go app on your phone (fastest to try)
  - Option B: Android Studio (Android emulator)
  - Option C: Xcode (iOS simulator; macOS only)

Helpful docs:
- Expo: https://docs.expo.dev/
- Android Studio install: https://docs.expo.dev/workflow/android-studio-emulator/
- iOS Simulator (macOS): https://docs.expo.dev/workflow/ios-simulator/

## Project Structure

- `Plantgo-app/` – Expo app source (this is where you run commands)
- `Plantgo-app/app/` – App routes and screens (Expo Router)

## Quick Start

1) Navigate into the app folder

```bash
cd Plantgo-app
```

2) Install dependencies

```bash
npm install
```

3) Start the development server (Expo)

```bash
npm run start
# or
npx expo start
```

4) Open the app

- Press `a` to open Android emulator, or scan the QR in Expo Go (Android/iOS)
- Press `i` to open iOS simulator (macOS only)
- Press `w` to open Web

## Available Scripts (run inside `Plantgo-app/`)

- `npm run start` – Start Metro + Expo dev server
- `npm run android` – Start and open Android
- `npm run ios` – Start and open iOS simulator (macOS)
- `npm run web` – Start and open Web
- `npm run lint` – Lint with Expo config
- `npm run reset-project` – Reset starter template (moves example into `app-example/`)

## App Entry

- Entry file: `expo-router/entry`
- Router: Expo Router (file‑based routes in `Plantgo-app/app/`)

## Dependencies

These are installed automatically by `npm install`, listed here for reference.

### Runtime

- @expo/vector-icons: ^15.0.2
- @react-navigation/bottom-tabs: ^7.4.0
- @react-navigation/elements: ^2.6.3
- @react-navigation/native: ^7.1.8
- expo: ^54.0.17
- expo-av: ^16.0.7
- expo-camera: ~17.0.8
- expo-constants: ~18.0.10
- expo-font: ~14.0.9
- expo-haptics: ~15.0.7
- expo-image: ~3.0.10
- expo-image-picker: ~17.0.8
- expo-linking: ~8.0.8
- expo-media-library: ^18.2.0
- expo-router: ~6.0.13
- expo-splash-screen: ~31.0.10
- expo-status-bar: ~3.0.8
- expo-symbols: ~1.0.7
- expo-system-ui: ~6.0.8
- expo-web-browser: ~15.0.8
- lucide-react-native: ^0.545.0
- react: 19.1.0
- react-dom: 19.1.0
- react-native: ^0.81.5
- react-native-gesture-handler: ~2.28.0
- react-native-reanimated: ~4.1.1
- react-native-safe-area-context: ~5.6.0
- react-native-screens: ~4.16.0
- react-native-view-shot: ^4.0.3
- react-native-web: ~0.21.0
- react-native-worklets: 0.5.1

### Dev

- @types/react: ~19.1.0
- eslint: ^9.25.0
- eslint-config-expo: ~10.0.0
- typescript: ~5.9.2

## Environment Notes

- Use Node 18 or 20 LTS. Clear caches if you switch versions.
- Android: Install Android Studio + SDK. Ensure an emulator is created. On Windows, you may need to set `ANDROID_HOME` and add platform-tools to `PATH`.
- iOS: Requires macOS + Xcode. Not available on Windows.

## Troubleshooting

- Metro cache issues
  ```bash
  npx expo start -c
  ```
- Android device not detected
  - Enable USB debugging (Developer options)
  - Run `adb devices` (from Android platform-tools) and trust the PC
- Dependency errors after pulling changes
  ```bash
  rm -rf node_modules package-lock.json
  npm install
  ```
- If the starter template code is in your way
  ```bash
  npm run reset-project
  ```

## Building (optional)

For production builds, use EAS (Expo Application Services):
- https://docs.expo.dev/build/introduction/
- Requires an Expo account and `eas-cli` (`npm i -g eas-cli`)

---

If you share this project, tell others to follow the Quick Start section from `Plantgo-app/`.
