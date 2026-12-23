plugins {
    id("com.android.application") version "8.11.1"
    id("org.jetbrains.kotlin.android") version "2.2.0"
    id("org.jetbrains.kotlin.plugin.compose") version "2.2.0"
}

val origin = providers.gradleProperty("musicOrigin").orElse("https://music-share.bot.cd").get()
require(origin.matches(Regex("https://[A-Za-z0-9.-]+(:[0-9]+)?")))

android {
    namespace = "com.datashare.music"
    compileSdk = 36
    defaultConfig {
        applicationId = "com.datashare.music"
        minSdk = 26
        targetSdk = 36
        versionCode = 4
        versionName = "0.3.0"
        buildConfigField("String", "MUSIC_ORIGIN", "\"" + origin + "\"")
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin { jvmToolchain(17) }

dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.06.01"))
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.media3:media3-exoplayer:1.7.1")
    implementation("androidx.media3:media3-session:1.7.1")
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
}
