plugins {
    id("com.android.application") version "8.8.2"
    id("com.chaquo.python") version "17.2.0"
}

android {
    namespace = "io.github.fancyyan.banmu"
    compileSdk = 35
    defaultConfig {
        applicationId = "io.github.fancyyan.banmu.direct"
        versionCode = 10
        versionName = "0.4.0-beta5"
        minSdk = 26
        targetSdk = 35
        ndk { abiFilters += listOf("armeabi-v7a", "arm64-v8a") }
    }
    sourceSets.getByName("main") {
        manifest.srcFile("AndroidManifest.xml")
        java.srcDir("../src")
        assets.srcDir("../assets")
        assets.srcDir("../third_party")
        res.srcDir("../res")
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
    buildTypes.getByName("release") { isMinifyEnabled = false }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        System.getenv("BANMU_PYTHON")?.let { buildPython(it) }
        extractPackages("opencc", "certifi")
        pip {
            // Select by name so pip does not embed an absolute file:// URL.
            options("--no-deps", "--retries", "3", "--timeout", "45",
                    "--find-links", "build/wheels", "--only-binary=zeroconf")
            install("-r", "requirements.txt")
            install("zeroconf==0.146.0")
        }
    }
    sourceSets.getByName("main") {
        srcDir("python")
        srcDir("build/shared")
    }
}
