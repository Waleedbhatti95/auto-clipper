import os
import sys
import types
import whisper
from ai4bharat.transliteration import XlitEngine

# Windows compatibility fix
try:
    import numpy.random
except Exception:
    mock_random = types.ModuleType("numpy.random")
    mock_random.__path__ = []
    mock_bit_generator = types.ModuleType("numpy.random.bit_generator")
    class BitGenerator: pass
    class Generator: pass
    class RandomState: pass
    mock_bit_generator.BitGenerator = BitGenerator
    mock_random.bit_generator = mock_bit_generator
    mock_random.Generator = Generator
    mock_random.RandomState = RandomState
    sys.modules["numpy.random"] = mock_random
    sys.modules["numpy.random.bit_generator"] = mock_bit_generator
    import numpy as _np
    _np.random = mock_random

def format_time_ass(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centisecs = int((seconds - int(seconds)) * 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centisecs:02d}"

def generate_subtitles(video_path: str, output_ass_path: str, config: dict) -> str:
    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"Input video file not found: {video_path}")

    whisper_cfg = config.get("whisper", {})
    paths_cfg = config.get("paths", {})
    style_cfg = config.get("caption_styling", {})
    video_out_cfg = config.get("video_output", {})

    model_size = whisper_cfg.get("model_size", "small")
    language = whisper_cfg.get("language", "ur")
    models_dir = paths_cfg.get("models_dir", "models")

    font_name = style_cfg.get("font_name", "Arial")
    font_size = style_cfg.get("font_size", 55)
    primary_color = style_cfg.get("primary_color", "&H0000FFFF")
    outline_color = style_cfg.get("outline_color", "&H00000000")
    animation = style_cfg.get("animation", "pop").lower()
    alignment = style_cfg.get("alignment", 2) 
    margin_v = style_cfg.get("margin_v", 120)
    
    caption_script = style_cfg.get("script", "roman").lower()

    aspect_ratio = video_out_cfg.get("aspect_ratio", "16:9")
    if aspect_ratio == "16:9":
        res_x, res_y = 1920, 1080
    else:
        res_x, res_y = 1080, 1920

    os.makedirs(os.path.dirname(output_ass_path) or ".", exist_ok=True)
    os.makedirs(models_dir, exist_ok=True)

    abs_models_dir = os.path.abspath(models_dir)
    print(f"\n[Whisper] Looking for model in: {abs_models_dir}")
    model = whisper.load_model(model_size, download_root=abs_models_dir)

    print(f"[Whisper] Transcribing audio in Urdu...")
    result = model.transcribe(
        video_path, 
        language="ur", 
        word_timestamps=True, 
        task="transcribe",
        condition_on_previous_text=False,
        no_speech_threshold=0.6
    )

    # Initialize transliteration engine if Roman Urdu is selected
    xlit_engine = None
    if caption_script == "roman":
        print("[Whisper] Initializing Roman Urdu transliteration engine...")
        # 'indic' means Indic (Urdu) to Roman conversion
        xlit_engine = XlitEngine(src_script_type="indic", beam_width=10)

    ass_header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {res_x}
PlayResY: {res_y}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{primary_color},&H000000FF,{outline_color},&H00000000,-1,0,0,0,100,100,0,0,1,6,0,{alignment},10,10,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    dialogue_lines = []
    
    for segment in result.get("segments", []):
        words = segment.get("words", [])
        if not words: continue

        chunk_size = 3
        for i in range(0, len(words), chunk_size):
            chunk = words[i:i + chunk_size]
            start_time = chunk[0]["start"]
            end_time = chunk[-1].get("end", start_time + 1.0)
            
            original_text = " ".join([w["word"].strip() for w in chunk])
            if not original_text: continue

            final_text = original_text
            
            if caption_script == "roman" and xlit_engine:
                try:
                    # Transliterate the Urdu sentence to Roman Urdu
                    roman_text = xlit_engine.translit_sentence(original_text, lang_code="ur")
                    final_text = roman_text.lower()
                    print(f"Original: {original_text} -> Roman: {final_text}")
                except Exception as e:
                    print(f"Transliteration error: {e}")
                    final_text = original_text

            anim_tag = ""
            if animation == "fade":
                anim_tag = r"{\fad(100,100)}" 
            elif animation == "pop":
                anim_tag = r"{\t(0,200,\fscx110\fscy110)}"

            start_str = format_time_ass(start_time)
            end_str = format_time_ass(end_time)
            dialogue_lines.append(f"Dialogue: 0,{start_str},{end_str},Default,,0,0,0,,{anim_tag}{final_text}")

    with open(output_ass_path, "w", encoding="utf-8") as f:
        f.write(ass_header + "\n".join(dialogue_lines))

    print(f"[Whisper] Completed: Captions saved to: '{output_ass_path}'")
    return os.path.abspath(output_ass_path)