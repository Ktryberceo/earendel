import Cocoa
import MetalKit

/// The decorative sky behind the first-start screen (EAR-131-UX01, docs/design/setup-screen.md):
/// the approved procedural shader ported to Metal, compiled from source at runtime so the build
/// needs no Metal toolchain step. It knows nothing about setup: it only draws a sky.
final class SetupBackdrop: NSView, MTKViewDelegate {
    private(set) var sky: SetupSky
    private(set) var motion: BackdropMotion
    var onMotionChange: ((BackdropMotion) -> Void)?

    private var metal: MTKView?
    private var pipeline: MTLRenderPipelineState?
    private var queue: MTLCommandQueue?
    private let fallback = CAGradientLayer()
    private let shade = CAGradientLayer()
    private let floorShade = CAGradientLayer()
    private let grain = CALayer()
    private var elapsed: Float = 12
    private var lastFrame: CFTimeInterval = 0
    private var fadeFrom: SetupSky
    private var fadeStart: CFTimeInterval = 0
    private var fadeLength: Double = 0
    private var observers: [NSObjectProtocol] = []
    private var windowObservers: [NSObjectProtocol] = []

    /// `rendering: false` keeps the static composition only (tests, or a Mac without Metal).
    init(sky: SetupSky, rendering: Bool = true, systemReduced: Bool = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion) {
        self.sky = sky
        fadeFrom = sky
        motion = BackdropMotion(systemReduced: systemReduced)
        super.init(frame: .zero)
        wantsLayer = true
        layer?.backgroundColor = NSColor(srgbRed: 0.039, green: 0.078, blue: 0.141, alpha: 1).cgColor
        fallback.type = .radial
        fallback.startPoint = CGPoint(x: 0.83, y: 0.70)
        fallback.endPoint = CGPoint(x: 1.83, y: 1.70)
        fallback.locations = [0, 0.32, 0.73]
        layer?.addSublayer(fallback)
        if rendering { startMetal() }
        motion.renderer = pipeline != nil
        // The shade keeps the reading side calm: dark on the left, open on the right and top.
        shade.startPoint = CGPoint(x: 0, y: 0.5); shade.endPoint = CGPoint(x: 1, y: 0.5)
        shade.colors = [ink(0.8), ink(0.58), ink(0.04)]
        shade.locations = [0, 0.45, 1]
        floorShade.startPoint = CGPoint(x: 0.5, y: 0); floorShade.endPoint = CGPoint(x: 0.5, y: 1)
        floorShade.colors = [ink(0.77), ink(0), ink(0), ink(0.13)]
        floorShade.locations = [0, 0.38, 0.78, 1]
        grain.backgroundColor = NSColor(patternImage: grainImage()).cgColor
        grain.opacity = 0.085
        for sub in [shade, floorShade, grain] { layer?.addSublayer(sub) }
        setAccessibilityElement(false)
        paintFallback()
        let center = NSWorkspace.shared.notificationCenter
        observers.append(center.addObserver(forName: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification,
                                            object: nil, queue: .main) { [weak self] _ in
            self?.update { $0.systemReduced = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }
        })
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
    deinit {
        observers.forEach { NSWorkspace.shared.notificationCenter.removeObserver($0) }
        windowObservers.forEach { NotificationCenter.default.removeObserver($0) }
    }

    // MARK: Controls (called by the screen's switch, pause button and reduced-motion box)

    func choose(_ next: SetupSky) {
        guard next != sky else { return }
        fadeLength = motion.fadeDuration(changing: true)
        lastFade = fadeLength
        fadeFrom = fadeLength > 0 ? sky : next
        fadeStart = CACurrentMediaTime()
        sky = next
        paintFallback()
        refresh()
    }

    /// The crossfade length of the last switch (0 when it was immediate).
    private(set) var lastFade: Double = 0

    func setPaused(_ paused: Bool) { update { $0.paused = paused } }
    /// For SetupViewCheck: behave as if Metal were there, without creating it.
    func simulateRenderer(_ available: Bool) { update { $0.renderer = available } }
    func setManualReduced(_ reduced: Bool) { update { $0.manualReduced = reduced } }

    private func update(_ change: (inout BackdropMotion) -> Void) {
        let before = motion
        change(&motion)
        if motion.reduced { fadeLength = 0; fadeFrom = sky }
        guard motion != before else { return }
        refresh()
        onMotionChange?(motion)
    }

    // MARK: Lifecycle: suspended while the window is hidden or occluded

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        windowObservers.forEach { NotificationCenter.default.removeObserver($0) }
        windowObservers = []
        guard let window else { return }
        let names: [Notification.Name] = [NSWindow.didChangeOcclusionStateNotification, NSWindow.didMiniaturizeNotification,
                                          NSWindow.didDeminiaturizeNotification]
        for name in names {
            windowObservers.append(NotificationCenter.default.addObserver(forName: name, object: window, queue: .main) { [weak self] _ in
                self?.syncVisibility()
            })
        }
        syncVisibility()
    }

    private func syncVisibility() {
        guard let window else { return }
        let shown = window.occlusionState.contains(.visible) && !window.isMiniaturized
        update { $0.visible = shown }
    }

    override func layout() {
        super.layout()
        CATransaction.begin(); CATransaction.setDisableActions(true)
        for sub in [fallback, shade, floorShade, grain] { sub.frame = bounds }
        CATransaction.commit()
        if let metal {
            metal.frame = bounds
            // The prototype's internal resolution: at most 1000 × 760, scaled up by the layer.
            let scale = min(1, 1000 / max(bounds.width, 1), 760 / max(bounds.height, 1))
            metal.drawableSize = CGSize(width: max(1, (bounds.width * scale).rounded()), height: max(1, (bounds.height * scale).rounded()))
            metal.draw()
        }
    }

    private func refresh() {
        guard let metal else { return }
        let fading = fadeLength > 0 && CACurrentMediaTime() - fadeStart < fadeLength
        // Running or fading: 24 frames a second. Otherwise one static frame.
        metal.isPaused = !(motion.running || (fading && motion.visible))
        lastFrame = 0
        if metal.isPaused { metal.draw() }
    }

    // MARK: Metal

    private func startMetal() {
        guard let device = MTLCreateSystemDefaultDevice(),
              let library = try? device.makeLibrary(source: Self.shader, options: nil),
              let vertex = library.makeFunction(name: "sky_vertex"),
              let fragment = library.makeFunction(name: "sky_fragment") else { return }
        let descriptor = MTLRenderPipelineDescriptor()
        descriptor.vertexFunction = vertex
        descriptor.fragmentFunction = fragment
        descriptor.colorAttachments[0].pixelFormat = .bgra8Unorm
        guard let state = try? device.makeRenderPipelineState(descriptor: descriptor) else { return }
        let view = MTKView(frame: bounds, device: device)
        view.colorPixelFormat = .bgra8Unorm
        view.autoResizeDrawable = false
        view.preferredFramesPerSecond = 24
        view.enableSetNeedsDisplay = false
        view.isPaused = true
        view.framebufferOnly = true
        view.layer?.isOpaque = true
        view.delegate = self
        addSubview(view)
        metal = view; pipeline = state; queue = device.makeCommandQueue()
        fallback.isHidden = true
    }

    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    func draw(in view: MTKView) {
        let now = CACurrentMediaTime()
        if motion.running {
            if lastFrame > 0 { elapsed += Float(min(now - lastFrame, 0.1)) }
            lastFrame = now
        }
        var amount: Float = 1
        if fadeLength > 0 {
            let x = min(1, (now - fadeStart) / fadeLength)
            amount = Float(x < 0.5 ? 2 * x * x : 1 - pow(-2 * x + 2, 2) / 2)
            if x >= 1 { fadeLength = 0; fadeFrom = sky; if !motion.running { view.isPaused = true } }
        }
        guard let pipeline, let queue, let pass = view.currentRenderPassDescriptor, let drawable = view.currentDrawable,
              let buffer = queue.makeCommandBuffer(), let encoder = buffer.makeRenderCommandEncoder(descriptor: pass) else { return }
        var uniforms: [Float] = [Float(view.drawableSize.width), Float(view.drawableSize.height), elapsed,
                                 fadeFrom.variant, sky.variant, amount, motion.reduced ? 0.85 : 1, 0]
        encoder.setRenderPipelineState(pipeline)
        encoder.setFragmentBytes(&uniforms, length: uniforms.count * MemoryLayout<Float>.size, index: 0)
        encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
        encoder.endEncoding()
        buffer.present(drawable)
        buffer.commit()
    }

    // MARK: Static parts

    /// The approved sky gradient, shown when Metal is not available.
    private func paintFallback() {
        let centre = sky == .nebulosa ? (0x57, 0x50, 0x4d) : (0x41, 0x41, 0x63)
        let middle = sky == .nebulosa ? (0x25, 0x37, 0x4b) : (0x25, 0x2b, 0x4b)
        fallback.colors = [rgb(centre), rgb(middle), rgb((0x0a, 0x14, 0x24))]
    }

    private func ink(_ alpha: CGFloat) -> CGColor { NSColor(srgbRed: 6 / 255, green: 14 / 255, blue: 26 / 255, alpha: alpha).cgColor }
    private func rgb(_ c: (Int, Int, Int)) -> CGColor {
        NSColor(srgbRed: CGFloat(c.0) / 255, green: CGFloat(c.1) / 255, blue: CGFloat(c.2) / 255, alpha: 1).cgColor
    }

    /// A still film grain, 180 pt square, from a fixed seed: no image file, no randomness per launch.
    private func grainImage() -> NSImage {
        let side = 180
        var seed: UInt32 = 0x9E3779B9
        var pixels = [UInt8](repeating: 0, count: side * side * 4)
        for i in 0..<(side * side) {
            seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5
            let v = UInt8(truncatingIfNeeded: seed >> 24) / 2
            pixels[i * 4] = v; pixels[i * 4 + 1] = v; pixels[i * 4 + 2] = v; pixels[i * 4 + 3] = v
        }
        let image = NSImage(size: NSSize(width: side, height: side))
        if let provider = CGDataProvider(data: Data(pixels) as CFData),
           let cg = CGImage(width: side, height: side, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: side * 4,
                            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                            provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent) {
            image.addRepresentation(NSBitmapImageRep(cgImage: cg))
        }
        return image
    }

    /// The approved prototype's fragment shader (Nebulosa = variant 0, Polvere stellare = 2),
    /// translated line by line from GLSL. `pow(x, 2.)` on a signed x became x * x.
    static let shader = """
    #include <metal_stdlib>
    using namespace metal;
    struct Out { float4 position [[position]]; };
    struct Uniforms { float2 resolution; float time; float from; float to; float amount; float saturation; float pad; };

    vertex Out sky_vertex(uint id [[vertex_id]]) {
        float2 corners[3] = { float2(-1, -1), float2(3, -1), float2(-1, 3) };
        Out out; out.position = float4(corners[id], 0, 1); return out;
    }
    static float hash(float2 p) { return fract(sin(dot(p, float2(127.1, 311.7))) * 43758.5453); }
    static float noise(float2 p) {
        float2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
        return mix(mix(hash(i), hash(i + float2(1, 0)), f.x), mix(hash(i + float2(0, 1)), hash(i + float2(1, 1)), f.x), f.y);
    }
    static float fbm(float2 p) {
        float v = 0.0, a = 0.52; float2x2 m = float2x2(float2(0.8, 0.6), float2(-0.6, 0.8));
        for (int i = 0; i < 5; i++) { v += a * noise(p); p = m * p * 2.04 + float2(13.7, 8.2); a *= 0.5; }
        return v;
    }
    static float3 stars(float2 p, float scale, float speed, float time) {
        float2 pos = p * scale + float2(time * speed, 0.0);
        float2 id = floor(pos), f = fract(pos) - 0.5;
        float rnd = hash(id);
        float2 offset = float2(hash(id + 2.0), hash(id + 5.0)) * 0.65 - 0.325;
        float r = length(f - offset);
        float star = (1.0 - smoothstep(0.005, 0.048, r)) * step(0.975, rnd);
        return float3(0.73, 0.84, 1.0) * star * (0.3 + 0.7 * hash(id + 7.0));
    }
    static float3 sky(float2 uv, float2 resolution, float time, float variant) {
        float aspect = resolution.x / resolution.y;
        float2 p = float2(uv.x * aspect, uv.y);
        float t = time * 0.055;
        float3 col = float3(0.028, 0.051, 0.088);
        if (variant < 0.5) {
            float2 q = p * 2.15;
            float2 warp = float2(fbm(q + float2(t * 0.27, t * 0.08)), fbm(q + float2(6.2, -t * 0.22)));
            float n = fbm(q + warp * 2.8 + float2(-t * 0.2, t * 0.1));
            float filament = fbm(q * 2.0 + warp * 3.0 + float2(t * 0.1, 0.0));
            float y = (uv.y - 0.56 - 0.2 * sin(uv.x * 4.8 + n * 2.5)) / 0.31;
            float band = exp(-y * y);
            float glow = smoothstep(0.25, 0.78, n) * band;
            float3 teal = float3(0.12, 0.42, 0.47), copper = float3(0.74, 0.34, 0.20);
            float warm = smoothstep(0.32, 0.8, uv.x + uv.y * 0.12 + noise(q) * 0.15);
            col += mix(teal, copper, warm) * glow * 0.94;
            float lit = max(0.0, filament * glow);
            col += float3(0.74, 0.58, 0.37) * lit * lit * 0.9;
            col *= 0.78 + 0.28 * filament;
        } else {
            float2 q = p; q.x += t * 0.16; q.y += t * 0.045;
            float n = fbm(q * 3.0);
            float lane = uv.y - 0.42 - (uv.x - 0.5) * 0.6;
            float z = (lane + (n - 0.5) * 0.28) / 0.20;
            float band = exp(-z * z);
            float cloud = fbm(q * 5.0 + float2(fbm(q * 2.0), t * 0.12));
            col += mix(float3(0.23, 0.18, 0.48), float3(0.48, 0.54, 0.67), cloud) * band * cloud * 0.9;
            col += float3(0.43, 0.32, 0.60) * exp(-abs(lane) / 0.07) * cloud * 0.15;
            float2 dotp = (p + float2(t * 0.025, t * 0.009)) * 155.0;
            float2 id = floor(dotp), f = fract(dotp) - 0.5;
            float dust = (1.0 - smoothstep(0.025, 0.10, length(f))) * step(0.80, hash(id)) * band;
            col += float3(0.69, 0.70, 0.83) * dust * 0.65;
        }
        float travel = variant > 1.5 ? 0.06 : 0.0;
        col += stars(p, 51.0, travel, time) + stars(p + float2(8.0, 2.0), 91.0, travel * 0.55, time) * 0.55;
        col *= 1.0 - 0.34 * length((uv - 0.5) * 1.1);
        return col;
    }
    fragment float4 sky_fragment(Out in [[stage_in]], constant Uniforms& u [[buffer(0)]]) {
        float2 uv = float2(in.position.x, u.resolution.y - in.position.y) / u.resolution;
        float3 col = sky(uv, u.resolution, u.time, u.to);
        if (u.amount < 1.0) { col = mix(sky(uv, u.resolution, u.time, u.from), col, u.amount); }
        float grey = dot(col, float3(0.2126, 0.7152, 0.0722));
        return float4(mix(float3(grey), col, u.saturation), 1.0);
    }
    """
}
