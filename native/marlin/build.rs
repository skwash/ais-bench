// Records the compiler and profile in the binary so the timing sidecar can show the build.
use std::process::Command;

fn main() {
    let rustc = std::env::var("RUSTC").unwrap_or_else(|_| "rustc".into());
    let version = Command::new(rustc)
        .arg("--version")
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_else(|_| "unknown".into());
    println!("cargo:rustc-env=BUILD_COMPILER={version}");
    let flags = format!(
        "profile={} opt-level={} target={} encoded-rustflags={}",
        std::env::var("PROFILE").unwrap_or_default(),
        std::env::var("OPT_LEVEL").unwrap_or_default(),
        std::env::var("TARGET").unwrap_or_default(),
        std::env::var("CARGO_ENCODED_RUSTFLAGS").unwrap_or_default().replace('\u{1f}', " "),
    );
    println!("cargo:rustc-env=BUILD_FLAGS={flags}");
    // The pinned crate version and checksum come from Cargo.lock.
    let lock = std::fs::read_to_string("Cargo.lock").unwrap_or_default();
    let mut version = "unknown".to_string();
    let mut checksum = String::new();
    let mut in_crate = false;
    for line in lock.lines() {
        if line == "name = \"marlin-ais\"" {
            in_crate = true;
        } else if in_crate && line.starts_with("version = ") {
            version = line.trim_start_matches("version = ").trim_matches('"').to_string();
        } else if in_crate && line.starts_with("checksum = ") {
            checksum = line.trim_start_matches("checksum = ").trim_matches('"').to_string();
            break;
        }
    }
    println!("cargo:rustc-env=MARLIN_AIS_VERSION={version}");
    println!("cargo:rustc-env=MARLIN_AIS_CHECKSUM={checksum}");
    println!("cargo:rerun-if-changed=Cargo.lock");
    println!("cargo:rerun-if-changed=build.rs");
}
