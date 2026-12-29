import SwiftUI

extension Color {
    static let ink = Color(red: 0.055, green: 0.335, blue: 0.805)
    static let barBlue = LinearGradient(
        colors: [Color(red: 0.32, green: 0.67, blue: 1), Color(red: 0.08, green: 0.37, blue: 0.94)],
        startPoint: .leading, endPoint: .trailing)
}

extension View {
    func glassInset(radius: CGFloat = 15) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        return background(
            LinearGradient(colors: [.white.opacity(0.42), .white.opacity(0.21)],
                           startPoint: .topLeading, endPoint: .bottomTrailing), in: shape
        )
        .overlay {
            shape.strokeBorder(LinearGradient(colors: [.white.opacity(0.96), .black.opacity(0.065), .white.opacity(0.72)],
                                             startPoint: .topLeading, endPoint: .bottomTrailing))
                .allowsHitTesting(false)
        }
    }
}
