import java.util.Properties

plugins {
    id("com.android.application")
    // START: FlutterFire Configuration
    id("com.google.gms.google-services")
    // END: FlutterFire Configuration
    id("kotlin-android")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// The key that signs the public app. It lives outside the repository, in the owner's home folder, so that no commit,
// clean-up or deleted folder can touch it: make-signing-key.ps1 makes it. TOEPWAR_SIGNING_DIR points somewhere else.
val signingDir = File(
    System.getenv("TOEPWAR_SIGNING_DIR") ?: File(System.getProperty("user.home"), "toepwar-signing").path
)
val signingFile = File(signingDir, "key.properties")
val signing = Properties().apply { if (signingFile.exists()) signingFile.inputStream().use { load(it) } }

android {
    namespace = "app.toepwar"
    // Google Play takes new apps only from API 36 on (since 2026-08-31). Flutter 3.32's own numbers are 35.
    compileSdk = 36
    ndkVersion = "27.0.12077973"

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
        isCoreLibraryDesugaringEnabled = true
    }

    kotlinOptions {
        jvmTarget = "1.8"
    }


    dependencies {
        coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")
    }


    defaultConfig {
        // The app's permanent name on phones and in Google Play (toepwar.app, turned around). Changing it makes a
        // different app: everyone would have to install again. google-services.json must hold the same name.
        applicationId = "app.toepwar"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = 23
        targetSdk = 36
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (signingFile.exists()) {
            create("release") {
                storeFile = File(signingDir, signing.getProperty("storeFile"))
                storePassword = signing.getProperty("storePassword")
                keyAlias = signing.getProperty("keyAlias")
                keyPassword = signing.getProperty("storePassword")
            }
        }
    }

    buildTypes {
        release {
            // Without the owner's key a release build still works for testing, signed with this computer's debug key.
            // Never hand such a file out: check-release.ps1 tells the two apart.
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }
}

flutter {
    source = "../.."
}
