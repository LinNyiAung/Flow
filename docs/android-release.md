# The public Android app

The app's permanent ID is `app.toepwar`. The earlier test files had another ID (`com.example.frontend`): a phone sees the public app as a new app, so uninstall the test version first. Nothing is lost; the data is on the server.

## Once

1. **Firebase** (for notifications): at https://console.firebase.google.com open `toepwar-ai` → ⚙ Project settings → General → Your apps → Add app → Android. Package name `app.toepwar`, nickname `Toe Pwar`, no fingerprint. Download `google-services.json` and put it in place of `frontend/android/app/google-services.json`. The remaining steps Firebase shows are already done.
2. **The signing key**, made by the owner in a terminal:

   ```powershell
   powershell -ExecutionPolicy Bypass -File frontend\android\make-signing-key.ps1
   ```

   It is saved in `C:\Users\<you>\toepwar-signing`, outside the repository. Keep a copy of that folder and its password somewhere safe. **If the key is lost, no update can be installed over the app any more.** It never goes into git or a chat.

## Every release

1. Raise `version:` in `frontend/pubspec.yaml`: both the version and the number after `+`, which must always grow (`1.0.1+2`).
2. Build, in `frontend`, for phones only (the x86 part is for emulators and adds 25 MB):

   ```powershell
   flutter build apk --release --target-platform android-arm,android-arm64 --dart-define=API_BASE_URL=https://api.toepwar.app
   ```

3. Check it. Only a file that says "Fit to hand out" goes out:

   ```powershell
   powershell -ExecutionPolicy Bypass -File android\check-release.ps1 build\app\outputs\flutter-apk\app-release.apk
   ```

4. Put it online. It is checked once more, sent to the server and downloaded again to compare; it asks for your key's passphrase a few times:

   ```powershell
   powershell -ExecutionPolicy Bypass -File deploy\publish-android.ps1 <file.apk>
   ```

   The first time it also sets up the address `https://toepwar.app/download/` on the server (`deploy/server/add-download.sh`). Nobody is offered the app yet.
5. Try the file from that address on a phone. Then add the version with the address on the admin **App versions** page: the website's and the web app's "Download for Android" links appear by themselves.

## Google Play, later

The same ID and key can go to Google Play (build with `flutter build appbundle`). Before that:

- **Plans:** an app in Google Play may not send people to KBZPay or WavePay for Plus and Pro. Either it sells through Google's own payment, or it only shows the plan someone already has. The policy: https://support.google.com/googleplay/android-developer/answer/10281818
- **Account:** 25 USD once and an identity check. A new personal account first needs a closed test with 12 people for 14 days; a company account does not.
- **The pages Google asks for** are on the website: `/privacy/` and `/delete-account/`. They are made from the app's texts (`frontend/test/website_policy_pages_test.dart`).

Since September 2026 Google also asks developers to register apps that are installed from outside Google Play. Installs from a website are not covered yet; Google says all apps and more countries follow in 2027 and later: https://developer.android.com/developer-verification
