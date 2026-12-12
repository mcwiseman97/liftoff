import SwiftUI

@main
struct LiftoffSampleApp: App {
    var body: some Scene {
        WindowGroup { Text("Liftoff sample \(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")").padding(40) }
    }
}
