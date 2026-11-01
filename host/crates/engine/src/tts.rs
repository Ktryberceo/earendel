//! The speech server's pure parts (`earendel-tts`, a Kokoro voice through sherpa-onnx's C API):
//! which voice and language a request asks for, the text a voice can read, and the WAV it answers.

/// A Kokoro v1.0 voice: the language its text is read in (espeak-ng's) and its speaker id.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct KokoroVoice {
    pub lang: &'static str,
    pub sid: i32,
}

/// Open WebUI's `voice` → Kokoro voice. Italian unless the request names English: Arc speaks the
/// person's language, and the voice is a setting the person changes (Impostazioni → Audio).
pub fn kokoro_voice(name: &str) -> KokoroVoice {
    match name.trim().to_ascii_lowercase().as_str() {
        "it-m" | "nicola" | "im_nicola" => KokoroVoice { lang: "it", sid: 36 },
        "en" | "en-us" | "heart" | "af_heart" => KokoroVoice { lang: "en-us", sid: 3 },
        "en-m" | "michael" | "am_michael" => KokoroVoice { lang: "en-us", sid: 16 },
        _ => KokoroVoice { lang: "it", sid: 35 }, // if_sara
    }
}

/// What a voice should read of a chat sentence: Markdown marks, code fences, links' addresses and
/// emoji are not spoken; whitespace is collapsed. Empty when nothing is left to say.
pub fn speakable(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut chars = text.chars().peekable();
    while let Some(c) = chars.next() {
        match c {
            // [label](address): the label is read, the address is not.
            ']' if chars.peek() == Some(&'(') => {
                for d in chars.by_ref() {
                    if d == ')' {
                        break;
                    }
                }
            }
            '*' | '_' | '`' | '#' | '>' | '[' | ']' | '|' | '~' => out.push(' '),
            c if is_pictograph(c) => out.push(' '),
            c => out.push(c),
        }
    }
    out.split_whitespace().map(say_as).collect::<Vec<_>>().join(" ")
}

/// Words a voice reads wrong as written: Arc's name in Italian came back as "Archie"
/// (2026-11-01, whisper reading Kokoro's audio); "Ark" keeps the hard sound.
fn say_as(word: &str) -> String {
    let core = word.trim_end_matches(|c: char| !c.is_alphanumeric());
    match core {
        "Arc" | "ARC" => format!("Ark{}", &word[core.len()..]),
        _ => word.to_string(),
    }
}

fn is_pictograph(c: char) -> bool {
    matches!(c as u32, 0x1F000..=0x1FAFF | 0x2600..=0x27BF | 0xFE0F | 0x200D)
}

/// 16-bit mono PCM WAV of `samples` (-1..1) at `rate`.
pub fn wav(samples: &[f32], rate: u32) -> Vec<u8> {
    let data_len = (samples.len() * 2) as u32;
    let mut b = Vec::with_capacity(44 + data_len as usize);
    b.extend_from_slice(b"RIFF");
    b.extend_from_slice(&(36 + data_len).to_le_bytes());
    b.extend_from_slice(b"WAVEfmt ");
    b.extend_from_slice(&16u32.to_le_bytes());
    b.extend_from_slice(&1u16.to_le_bytes());
    b.extend_from_slice(&1u16.to_le_bytes());
    b.extend_from_slice(&rate.to_le_bytes());
    b.extend_from_slice(&(rate * 2).to_le_bytes());
    b.extend_from_slice(&2u16.to_le_bytes());
    b.extend_from_slice(&16u16.to_le_bytes());
    b.extend_from_slice(b"data");
    b.extend_from_slice(&data_len.to_le_bytes());
    for s in samples {
        let v = (s.clamp(-1.0, 1.0) * 32767.0).round() as i16;
        b.extend_from_slice(&v.to_le_bytes());
    }
    b
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn voices_default_to_italian_and_name_english() {
        assert_eq!(kokoro_voice("it"), KokoroVoice { lang: "it", sid: 35 });
        assert_eq!(kokoro_voice(""), KokoroVoice { lang: "it", sid: 35 });
        assert_eq!(kokoro_voice("alloy"), KokoroVoice { lang: "it", sid: 35 }, "Open WebUI's default name");
        assert_eq!(kokoro_voice("it-m").sid, 36);
        assert_eq!(kokoro_voice("EN").lang, "en-us");
    }

    #[test]
    fn markdown_links_and_emoji_are_not_read() {
        assert_eq!(speakable("**Fatto!** Il file `main.rs` compila 🎉"), "Fatto! Il file main.rs compila");
        assert_eq!(speakable("Vedi [la guida](https://example.com/x) per i dettagli."), "Vedi la guida per i dettagli.");
        assert_eq!(speakable("## Passi\n> nota"), "Passi nota");
        assert_eq!(speakable("```\n"), "");
        assert_eq!(speakable("Ciao, sono Arc. Arc, Arcobaleno!"), "Ciao, sono Ark. Ark, Arcobaleno!");
    }

    #[test]
    fn the_wav_is_16_bit_mono_at_the_voice_rate() {
        let w = wav(&[0.0, 1.0, -1.0, 2.0], 24000);
        assert_eq!(&w[..4], b"RIFF");
        assert_eq!(u16::from_le_bytes([w[22], w[23]]), 1);
        assert_eq!(u32::from_le_bytes([w[24], w[25], w[26], w[27]]), 24000);
        assert_eq!(w.len(), 44 + 8);
        assert_eq!(i16::from_le_bytes([w[46], w[47]]), 32767);
        assert_eq!(i16::from_le_bytes([w[50], w[51]]), 32767, "clipped, not wrapped");
    }
}
