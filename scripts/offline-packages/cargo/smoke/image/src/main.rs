//! image: draw a buffer, save a PNG, load it back and check a pixel.
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut img = image::RgbImage::new(64, 32);
    for (x, _y, px) in img.enumerate_pixels_mut() {
        *px = if x < 32 { image::Rgb([0, 128, 0]) } else { image::Rgb([255, 255, 255]) };
    }
    let path = std::env::temp_dir().join("smoke-image.png");
    img.save(&path)?;
    let back = image::open(&path)?.to_rgb8();
    println!("smoke-image: {}x{} left={:?} right={:?}", back.width(), back.height(), back.get_pixel(1, 1).0, back.get_pixel(60, 1).0);
    Ok(())
}
