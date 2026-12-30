// Plain Maps' city map: one map with a card per city, see City.kt.
// Until Plain Maps 3.0 this was the "istanbul"/"ankara" product flavors of one app. Built into :app.
plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "app.plain.maps"
    compileSdk = 35
    defaultConfig { minSdk = 26 }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    // sea depth, fishing guide and dolmuş lines, shared with the desktop app
    sourceSets["main"].assets.srcDir(rootProject.file("../../shared/maps"))
    lint { abortOnError = false; checkReleaseBuilds = false }
}

kotlin {
    compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) }
}

tasks.withType<Test>().configureEach {
    testLogging { showStandardStreams = true } // the real-data checks print a report
    maxHeapSize = "3g"
    // real-data checks read the files named by these variables (skipped when unset)
    listOf("GTFS_DIR", "OSM_CELL", "OSM_PBF", "IETT_PLAN", "ANKARA_PBF", "EGO_DIR", "TRANSIT_REAL", "TRANSIT_TIMES").forEach { k -> System.getenv(k)?.let { environment(k, it) } }
}

dependencies {
    implementation(project(":shared"))
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303") // Android's own is only a stub in unit tests
}
