import SwiftUI

struct AgentIcon: View {
    let key: String
    var body: some View {
        if let icon = AgentPicker.icons[key] {
            Image(nsImage: icon)
                .renderingMode(["codex", "grokbuild", "copilot", "codebuddy"].contains(key) ? .template : .original)
                .resizable().scaledToFit()
                .frame(width: key == "agy" ? 26 : 20, height: key == "agy" ? 26 : 20)
                .background {
                    if key == "opencode" {
                        RoundedRectangle(cornerRadius: 4).fill(.white).padding(-1)
                    }
                }
                .overlay(alignment: .bottomTrailing) {
                    if key == "claude" {
                        Image(systemName: "terminal.fill")
                            .font(.system(size: 10))
                            .background(.background, in: .rect(cornerRadius: 2))
                            .offset(x: 3, y: 2)
                    }
                }
        } else {
            Image(systemName: "cpu").font(.title3)
        }
    }
}
