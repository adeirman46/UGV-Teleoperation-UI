plugins {
    alias(libs.plugins.android.application)
}

android {
    namespace = "com.example.pindadugv"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.example.pindadugv"
        // Naikkan minSdk ke 26 agar adaptive icon valid (Poco X7 sudah jauh di atas ini)
        minSdk = 26
        targetSdk = 35
        versionCode = 3
        versionName = "1.3"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    // Only keep English strings from libraries (AppCompat ships ~90 languages the app never shows)
    androidResources {
        localeFilters += listOf("en")
    }

    buildTypes {
        release {
            // R8: strip unused code from AppCompat / osmdroid / coroutines and unused resources
            isMinifyEnabled = true
            isShrinkResources = true
            // Extra keep rules live in src/main/keepRules/ (picked up automatically by AGP)
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            // Signed with the debug key so the APK installs directly (sideload).
            // Replace with a real release keystore before publishing to Play Store.
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    // Don't embed the (encrypted) dependency list in the APK signing block
    dependenciesInfo {
        includeInApk = false
        includeInBundle = false
    }

    // Drop metadata files that are never read at runtime
    packaging {
        resources {
            excludes += setOf(
                "/META-INF/*.version",
                "/META-INF/*.kotlin_module",
                "/kotlin/**",
                "/kotlin-tooling-metadata.json",
                "/DebugProbesKt.bin",
            )
        }
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.constraintlayout:constraintlayout:2.2.0")
    implementation("org.osmdroid:osmdroid-android:6.1.18")
    implementation("androidx.cardview:cardview:1.0.0")

    testImplementation(libs.junit)
    androidTestImplementation(libs.androidx.junit)
    androidTestImplementation(libs.androidx.espresso.core)
}