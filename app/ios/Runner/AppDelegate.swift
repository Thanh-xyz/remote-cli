import Flutter
import UIKit
import CoreLocation
import UserNotifications
import flutter_local_notifications

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  private let backgroundAuthorization = CLLocationManager()

  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    UNUserNotificationCenter.current().delegate = self as UNUserNotificationCenterDelegate
    FlutterLocalNotificationsPlugin.setPluginRegistrantCallback { registry in
      GeneratedPluginRegistrant.register(with: registry)
    }
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "RemoteCliBackground")!
    FlutterMethodChannel(name: "rc.background", binaryMessenger: registrar.messenger())
      .setMethodCallHandler { [weak self] call, result in
        guard call.method == "requestAlwaysAuthorization" else {
          result(FlutterMethodNotImplemented)
          return
        }
        // Geolocator requests When In Use first; its public API cannot upgrade it.
        self?.backgroundAuthorization.requestAlwaysAuthorization()
        result(nil)
      }
    FlutterMethodChannel(name: "rc.notifications", binaryMessenger: registrar.messenger())
      .setMethodCallHandler { call, result in
        if call.method == "getPermissionState" {
          UNUserNotificationCenter.current().getNotificationSettings { settings in
            let state: String
            switch settings.authorizationStatus {
            case .notDetermined: state = "unknown"
            case .denied: state = "denied"
            case .authorized, .provisional, .ephemeral: state = "granted"
            @unknown default:
              DispatchQueue.main.async {
                result(FlutterError(code: "unknown_permission", message: "Unknown notification authorization status", details: nil))
              }
              return
            }
            DispatchQueue.main.async { result(state) }
          }
          return
        }
        if call.method == "getCategories" {
          let center = UNUserNotificationCenter.current()
          center.getNotificationCategories { categories in
            center.getDeliveredNotifications { delivered in
              let inUse = Set(delivered.map { $0.request.content.categoryIdentifier })
              let saved = categories.filter { inUse.contains($0.identifier) }.map { category in
                ["id": category.identifier, "actions": category.actions.map { action in
                  ["id": action.identifier, "title": action.title, "destructive": action.options.contains(.destructive)]
                }] as [String: Any]
              }
              DispatchQueue.main.async { result(saved) }
            }
          }
          return
        }
        guard call.method == "registerCategory",
          let args = call.arguments as? [String: Any],
          let identifier = args["id"] as? String,
          let definitions = args["actions"] as? [[String: Any]] else {
          result(FlutterMethodNotImplemented)
          return
        }
        let actions = definitions.compactMap { definition -> UNNotificationAction? in
          guard let id = definition["id"] as? String,
            let title = definition["title"] as? String else { return nil }
          // Deliberately omit .foreground so a tap does not open the app.
          let options: UNNotificationActionOptions = definition["destructive"] as? Bool == true ? [.destructive] : []
          return UNNotificationAction(identifier: id, title: title, options: options)
        }
        let category = UNNotificationCategory(identifier: identifier, actions: actions, intentIdentifiers: [], options: [])
        let center = UNUserNotificationCenter.current()
        center.getNotificationCategories { categories in
          var merged = Set(categories.filter { $0.identifier != identifier })
          merged.insert(category)
          center.setNotificationCategories(merged)
          DispatchQueue.main.async { result(nil) }
        }
      }
    FlutterMethodChannel(name: "rc.clipboard", binaryMessenger: registrar.messenger())
      .setMethodCallHandler { call, result in
        switch call.method {
        case "hasImage":
          result(UIPasteboard.general.hasImages)
        case "readImage":
          guard let image = UIPasteboard.general.image else {
            result(nil)
            return
          }
          let maxDim: CGFloat = 2048
          let pixelWidth = image.size.width * image.scale
          let pixelHeight = image.size.height * image.scale
          let largest = max(pixelWidth, pixelHeight)
          let targetImage: UIImage
          if largest > maxDim, largest > 0 {
            let scale = maxDim / largest
            let newSize = CGSize(
              width: max(1, floor(pixelWidth * scale)),
              height: max(1, floor(pixelHeight * scale))
            )
            let format = UIGraphicsImageRendererFormat()
            format.scale = 1
            let renderer = UIGraphicsImageRenderer(size: newSize, format: format)
            targetImage = renderer.image { _ in
              image.draw(in: CGRect(origin: .zero, size: newSize))
            }
          } else {
            targetImage = image
          }
          if let jpg = targetImage.jpegData(compressionQuality: 0.85) {
            result(["bytes": FlutterStandardTypedData(bytes: jpg), "filename": "clipboard.jpg", "mimeType": "image/jpeg"])
          } else if let png = targetImage.pngData() {
            result(["bytes": FlutterStandardTypedData(bytes: png), "filename": "clipboard.png", "mimeType": "image/png"])
          } else {
            result(nil)
          }
        default:
          result(FlutterMethodNotImplemented)
        }
      }
  }
}
