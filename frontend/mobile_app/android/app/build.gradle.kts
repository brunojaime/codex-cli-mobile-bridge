import java.util.Properties

plugins {
    id("com.google.gms.google-services")
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    // The Flutter Gradle Plugin must be applied after the Android Gradle plugin.
    id("dev.flutter.flutter-gradle-plugin")
}

val keystoreProperties = Properties()
val keystorePropertiesFile = rootProject.file("key.properties")
val hasReleaseKeystore = keystorePropertiesFile.exists()
val allowDebugReleaseSigning =
    providers.gradleProperty("codex.allowDebugReleaseSigning").orNull == "true" ||
        System.getenv("CODEX_ALLOW_DEBUG_RELEASE_SIGNING") == "true"

if (hasReleaseKeystore) {
    keystorePropertiesFile.inputStream().use(keystoreProperties::load)
}

android {
    namespace = "com.example.codex_mobile_frontend"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
        isCoreLibraryDesugaringEnabled = true
    }

    buildFeatures {
        resValues = true
    }

    defaultConfig {
        applicationId = "com.example.codex_mobile_frontend"
        // Core-Telecom and the Car App Library (Android Auto) need 24+.
        minSdk = maxOf(flutter.minSdkVersion, 24)
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
        resValue("string", "app_name", "Codex Mobile Bridge")
    }

    // The on-device voice detector (sherpa-onnx + ONNX Runtime) ships big native
    // libraries per ABI: keep phones (64-bit ARM) and the emulator only, and
    // compress them in the APK (smaller download for the in-app updater).
    packaging {
        jniLibs {
            useLegacyPackaging = true
            excludes += listOf(
                "lib/armeabi-v7a/**",
                "lib/x86/**",
                "**/libsherpa-onnx-cxx-api.so",
            )
        }
    }

    flavorDimensions += "environment"
    productFlavors {
        create("prod") {
            dimension = "environment"
            resValue("string", "app_name", "Codex Mobile Bridge")
        }
        // Google Play (internal testing, Android Auto): Play rejects com.example
        // ids and self-updating APKs, so this build has its own id and no updater.
        create("play") {
            dimension = "environment"
            applicationId = "com.nienfos.bridge"
            resValue("string", "app_name", "Nienfos Bridge")
        }
        create("dev") {
            dimension = "environment"
            applicationId = "io.github.brunojaime.codexmobilebridge.dev"
            versionNameSuffix = "-dev"
            resValue("string", "app_name", "Codex Mobile Bridge DEV")
        }
    }

    signingConfigs {
        if (hasReleaseKeystore) {
            create("release") {
                keyAlias = keystoreProperties.getProperty("keyAlias")
                keyPassword = keystoreProperties.getProperty("keyPassword")
                storeFile = rootProject.file(keystoreProperties.getProperty("storeFile"))
                storePassword = keystoreProperties.getProperty("storePassword")
                keystoreProperties.getProperty("storeType")?.let { storeType = it }
            }
        }
    }

    buildTypes {
        release {
            signingConfig = if (hasReleaseKeystore) {
                signingConfigs.getByName("release")
            } else if (allowDebugReleaseSigning) {
                signingConfigs.getByName("debug")
            } else {
                throw GradleException(
                    "Release signing requires frontend/mobile_app/android/key.properties. " +
                        "For local non-publishable builds only, pass " +
                        "-Pcodex.allowDebugReleaseSigning=true.",
                )
            }
        }
    }
}

flutter {
    source = "../.."
}

dependencies {
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")
    // Android Auto: templated car screen and the conversation as a call.
    implementation("androidx.car.app:app:1.7.0")
    implementation("androidx.core:core-telecom:1.0.1")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
}
