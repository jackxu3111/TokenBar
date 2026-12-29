import SwiftUI
import ServiceManagement

struct LoginItemToggle: View {
    private let service = SMAppService.mainApp
    @State private var status = SMAppService.mainApp.status
    @State private var failure: String?

    var body: some View {
        HStack(spacing: 6) {
            Toggle("登录时自动启动", isOn: Binding(
                get: { status == .enabled },
                set: change
            ))
            .toggleStyle(.switch)
            .controlSize(.small)
            if status == .requiresApproval {
                Button("前往允许") { SMAppService.openSystemSettingsLoginItems() }
                    .buttonStyle(.link)
            }
            if let failure {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(.orange)
                    .help(failure)
                    .accessibilityLabel(failure)
            }
        }
        .onAppear { status = service.status }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            status = service.status
        }
    }

    private func change(_ enabled: Bool) {
        failure = nil
        defer { status = service.status }
        if enabled && service.status == .requiresApproval {
            SMAppService.openSystemSettingsLoginItems()
            return
        }
        do {
            if enabled { try service.register() }
            else { try service.unregister() }
        } catch {
            failure = error.localizedDescription
        }
    }
}
