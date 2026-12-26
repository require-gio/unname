fn main() {
    // Tauri tracks existing resources individually. Also pick up newly added notices.
    println!("cargo:rerun-if-changed=../../THIRD_PARTY_NOTICES");
    tauri_build::build()
}
