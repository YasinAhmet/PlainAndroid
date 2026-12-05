import java.util.Properties

// Plain Chinese: offline Mandarin practice. Speak (speech <-> text with a word-by-word breakdown), Library (A1-C2) and Quiz.
// The speech engines are bundled: sherpa-onnx (libs/sherpa-onnx-*.aar) + the models in src/main/assets/models
// (copied there by tools/copy_models.sh; they are not in the source tree).
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "app.plain.chinese"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.plain.chinese"
        minSdk = 29
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
        // arm64 = phones; x86_64 = the test emulator (plain34). Add -PphoneOnly to leave the emulator libraries out.
        ndk { abiFilters += if (project.hasProperty("phoneOnly")) listOf("arm64-v8a") else listOf("arm64-v8a", "x86_64") }
    }

    // Release key shared by all Plain apps: A:/Projects/PlainSigning (keep a backup of that folder).
    val plainKey = file("A:/Projects/PlainSigning/signing.properties")
    signingConfigs {
        if (plainKey.exists()) create("plain") {
            val p = Properties().apply { plainKey.inputStream().use { load(it) } }
            storeFile = file(p.getProperty("storeFile"))
            storePassword = p.getProperty("storePassword")
            keyAlias = p.getProperty("keyAlias")
            keyPassword = p.getProperty("keyPassword")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.findByName("plain") ?: signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    // the models are already dense data: storing them as they are makes them load faster
    androidResources { noCompress += listOf("onnx") }
    lint {
        abortOnError = false
        checkReleaseBuilds = false
    }
}

kotlin {
    compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) }
}

dependencies {
    implementation(project(":shared"))
    implementation(files("libs/sherpa-onnx-2.0.3.aar"))
    testImplementation("junit:junit:4.13.2")
}
