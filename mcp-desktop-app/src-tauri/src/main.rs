// Prevents additional console window on Windows in release
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod commands;
mod mcp_client;
mod types;

use commands::AppState;

fn main() {
    tauri::Builder::default()
        .manage(AppState::new())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_store::Builder::default().build())
        .invoke_handler(tauri::generate_handler![
            commands::connect_server,
            commands::disconnect_server,
            commands::list_servers,
            commands::list_tools,
            commands::call_tool,
            commands::list_resources,
            commands::read_resource,
            commands::list_prompts,
            commands::get_prompt,
            commands::get_rpc_log,
            commands::clear_rpc_log,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
