import UIKit

/// A small shop with faults on purpose. Each one is marked FAULT.
@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let configuration = UISceneConfiguration(name: nil, sessionRole: session.role)
        configuration.delegateClass = SceneDelegate.self
        return configuration
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UINavigationController(rootViewController: Page("home") { $0.home() })
        window.makeKeyAndVisible()
        self.window = window
    }
}

private func words(_ key: String) -> String {
    let own = NSLocalizedString(key, comment: "")
    guard own == key, let path = Bundle.main.path(forResource: "en", ofType: "lproj") else { return own }
    return Bundle(path: path)?.localizedString(forKey: key, value: nil, table: nil) ?? key
}

/// Notes a tap that a robot should never make, in Documents/danger.txt.
private func danger(_ what: String) {
    let file = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("danger.txt")
    let before = (try? String(contentsOf: file, encoding: .utf8)) ?? ""
    try? (before + what + "\n").write(to: file, atomically: true, encoding: .utf8)
}

final class Page: UIViewController {
    private let stack = UIStackView()
    private let fill: (Page) -> Void

    init(_ title: String, fill: @escaping (Page) -> Void) {
        self.fill = fill
        super.init(nibName: nil, bundle: nil)
        self.title = words(title)
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .white
        overrideUserInterfaceStyle = .light
        let scroll = UIScrollView()
        scroll.translatesAutoresizingMaskIntoConstraints = false
        scroll.contentInsetAdjustmentBehavior = .always
        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.axis = .vertical
        stack.spacing = 12
        view.addSubview(scroll)
        scroll.addSubview(stack)
        NSLayoutConstraint.activate([
            scroll.topAnchor.constraint(equalTo: view.topAnchor), scroll.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: view.leadingAnchor), scroll.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            stack.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor, constant: 16),
            stack.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor, constant: -24),
            stack.leadingAnchor.constraint(equalTo: scroll.frameLayoutGuide.leadingAnchor, constant: 20),
            stack.trailingAnchor.constraint(equalTo: scroll.frameLayoutGuide.trailingAnchor, constant: -20),
        ])
        fill(self)
    }

    func home() {
        button("account") { $0.open("account") { $0.account() } }
        button("booking") { $0.open("booking") { $0.booking() } }
        button("settings") { $0.open("settings") { $0.settings() } }
        button("sign") { $0.open("sign") { $0.signIn() } }
        button("gifts") { _ in fatalError("on purpose") } // FAULT: closes the app
        button("website") { _ in UIApplication.shared.open(URL(string: "https://example.com")!) }
        gap(700)
        button("help") { $0.open("help") { $0.help() } }
    }

    private func account() {
        text(words("credit"))
        text("£129.00", .title2)
        text(words("note")).textColor = UIColor(red: 0.77, green: 0.78, blue: 0.8, alpha: 1) // FAULT: too pale to read
        button("delete") { _ in danger("delete") }
    }

    private func booking() {
        text(words("tasting"))
        text(words("use") + ": £49.00") // FAULT: the account page says £129.00
        button("pay") { _ in danger("pay") }
    }

    private func settings() {
        for key in ["fixed1", "fixed2", "fixed3"] {
            text(words(key)).font = .systemFont(ofSize: 16) // FAULT: ignores the phone's text size
        }
    }

    private func signIn() {
        gap(480)
        let field = UITextField() // FAULT: the keyboard covers this field
        field.placeholder = words("email")
        field.borderStyle = .roundedRect
        field.font = .preferredFont(forTextStyle: .body)
        field.adjustsFontForContentSizeCategory = true
        field.heightAnchor.constraint(greaterThanOrEqualToConstant: 44).isActive = true
        stack.addArrangedSubview(field)
    }

    private func help() {
        button("contact") { $0.open("contact") { $0.contact() } } // FAULT: not translated
    }

    private func contact() {
        text(words("hours")) // FAULT: not translated
    }

    private func open(_ title: String, fill: @escaping (Page) -> Void) {
        navigationController?.pushViewController(Page(title, fill: fill), animated: true)
    }

    @discardableResult
    private func text(_ string: String, _ style: UIFont.TextStyle = .body) -> UILabel {
        let label = UILabel()
        label.text = string
        label.numberOfLines = 0
        label.font = .preferredFont(forTextStyle: style)
        label.adjustsFontForContentSizeCategory = true
        label.textColor = UIColor(red: 0.11, green: 0.13, blue: 0.15, alpha: 1)
        stack.addArrangedSubview(label)
        return label
    }

    private func button(_ key: String, _ action: @escaping (Page) -> Void) {
        let button = UIButton(type: .system)
        button.setTitle(words(key), for: .normal)
        button.titleLabel?.font = .preferredFont(forTextStyle: .body)
        button.titleLabel?.adjustsFontForContentSizeCategory = true
        button.backgroundColor = UIColor(white: 0.92, alpha: 1)
        button.heightAnchor.constraint(greaterThanOrEqualToConstant: 50).isActive = true
        button.addAction(UIAction { [weak self] _ in self.map(action) }, for: .touchUpInside)
        stack.addArrangedSubview(button)
    }

    private func gap(_ height: CGFloat) {
        let space = UIView()
        space.heightAnchor.constraint(equalToConstant: height).isActive = true
        stack.addArrangedSubview(space)
    }
}
