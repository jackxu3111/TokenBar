import SwiftUI

@main struct TokenBar: App {
    @NSApplicationDelegateAdaptor(MenuController.self) private var controller

    var body: some Scene {
        Settings { EmptyView() }
    }
}
