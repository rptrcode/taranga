# -*- coding: utf-8 -*-
"""Combined Google Colab pipeline:
1. Transcribe all .wav files in AUDIO_DIR to Kannada <basename>.txt (skips existing .txt).
2. Translate all Kannada .txt files to English <basename>_english.txt using Qwen2.5-7B-Instruct
   (skips existing _english.txt).

Note: Converting English/Kannada text into timestamped JSON/CSV schedules is done locally.
"""

# !nvidia-smi

# from google.colab import drive
# drive.mount("/content/drive")

# !pip install -q --upgrade pip
# !pip install -q torch torchaudio transformers librosa soundfile accelerate bitsandbytes

import argparse
import gc
import logging
import re
import sys
from pathlib import Path
from typing import List, Tuple

import torch
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    WhisperProcessor,
    pipeline,
)

ASR_MODEL_ID = "vasista22/whisper-kannada-small"
TRANSLATE_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"  # Or "Qwen/Qwen2.5-3B-Instruct" for faster runs

AUDIO_DIR = Path("/content/drive/MyDrive/kannada_audio/fm_schedules/")
OUT_DIR = AUDIO_DIR

SYSTEM_PROMPT = """You are a precise Kannada-to-English translator for Kannada radio program schedules.
Translate the Kannada radio schedule text inside <kannada_text> into clear, natural English.
Preserve programme names, schedule details, names, and numbers accurately without adding commentary, explanations, or extra text.
NUMBER / TIME FORMAT RULE: Write times and schedule numbers as plain 4-digit numbers with NO colon (for example: 1030, 1130, 1525, 1570). Do not use colons like 11:30 or 15:70 when formatting schedule times/numbers.
Output ONLY the English translation."""

KANNADA_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")

logger = logging.getLogger("collab_pipeline")


def configure_logging(verbose: bool) -> None:
    """Configures console logging level and format."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )


def free_gpu_memory(*objs: object) -> None:
    """Releases model references and clears CUDA cache between pipeline stages."""
    for obj in objs:
        del obj
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


# ---------------------------------------------------------------------------
# Step 1: WAV -> Kannada Transcript (.txt)
# ---------------------------------------------------------------------------


def load_asr_pipeline(model_id: str = ASR_MODEL_ID):
    """Initializes the Whisper Kannada ASR pipeline."""
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    logger.info("Loading ASR model '%s' on %s (%s)...", model_id, device, dtype)

    asr_pipe = pipeline(
        "automatic-speech-recognition",
        model=model_id,
        torch_dtype=dtype,
        device=device,
        chunk_length_s=25,
        stride_length_s=4,
    )
    processor = WhisperProcessor.from_pretrained(model_id)

    # Re-populate missing legacy configs on the fly to support modern Hugging Face pipelines
    vocab = processor.tokenizer.get_vocab()
    asr_pipe.model.generation_config.lang_to_id = vocab
    asr_pipe.model.generation_config.task_to_id = {"transcribe": 50359, "translate": 50358}
    asr_pipe.model.generation_config.language = "kannada"
    asr_pipe.model.generation_config.task = "transcribe"
    return asr_pipe


def transcribe_directory(audio_dir: Path, out_dir: Path, model_id: str = ASR_MODEL_ID) -> List[Path]:
    """Transcribes all .wav files in audio_dir to <basename>.txt in out_dir, skipping existing."""
    if not audio_dir.is_dir():
        logger.error("Audio directory not found: %s", audio_dir)
        sys.exit(1)

    out_dir.mkdir(parents=True, exist_ok=True)
    wav_files = sorted(
        p for p in audio_dir.iterdir() if p.is_file() and p.suffix.lower() == ".wav"
    )
    if not wav_files:
        logger.info("No .wav files found in %s", audio_dir)
        return []

    pending: List[Tuple[Path, Path]] = []
    txt_outputs: List[Path] = []
    skipped = 0

    for wav_path in wav_files:
        txt_path = out_dir / f"{wav_path.stem}.txt"
        txt_outputs.append(txt_path)
        if txt_path.exists():
            logger.info("[skip] Transcript already exists: %s", txt_path.name)
            skipped += 1
        else:
            pending.append((wav_path, txt_path))

    if not pending:
        logger.info("Step 1 complete: 0 transcribed, %d skipped, 0 failed.", skipped)
        return [p for p in txt_outputs if p.exists()]

    asr_pipe = load_asr_pipeline(model_id)
    transcribed = 0
    failed = 0

    try:
        for idx, (wav_path, txt_path) in enumerate(pending, 1):
            logger.info("[%d/%d] Transcribing %s...", idx, len(pending), wav_path.name)
            try:
                result = asr_pipe(str(wav_path))
                transcript = result["text"].strip()
                txt_path.write_text(transcript, encoding="utf-8")
                logger.info("[ok] Saved transcript: %s", txt_path.name)
                transcribed += 1
            except Exception as exc:
                logger.warning("Failed to transcribe %s: %s", wav_path.name, exc)
                failed += 1
    finally:
        # Free ASR model VRAM before loading the 4-bit LLM translator on T4
        free_gpu_memory(asr_pipe)

    logger.info("Step 1 complete: %d transcribed, %d skipped, %d failed.", transcribed, skipped, failed)
    return [p for p in txt_outputs if p.exists()]


# ---------------------------------------------------------------------------
# Step 2: Kannada Transcript (.txt) -> English Transcript (_english.txt)
# ---------------------------------------------------------------------------


def normalize_kannada_numbers(text: str) -> str:
    """Converts Kannada Unicode digits to ASCII and removes colons in HH:MM numbers."""
    text = text.translate(KANNADA_DIGITS)
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", lambda m: f"{int(m.group(1)):02d}{m.group(2)}", text)
    return text


def load_t4_translator(model_id: str = TRANSLATE_MODEL_ID):
    """Loads 4-bit quantized Qwen translator for Colab T4 GPU."""
    assert torch.cuda.is_available(), "Switch Colab runtime to a GPU (T4) first."
    logger.info("Loading translator model '%s' (4-bit nf4)...", model_id)
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.float16,
    )
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(
        model_id,
        quantization_config=bnb_config,
        device_map="auto",
        torch_dtype=torch.float16,
    )
    model.eval()
    return tokenizer, model


def chunk_text(text: str, max_chars: int = 1200) -> List[str]:
    """Splits long Kannada text into chunks under max_chars."""
    paragraphs = [p.strip() for p in re.split(r"\n+", text.strip()) if p.strip()]
    chunks: List[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            for i in range(0, len(para), max_chars):
                chunks.append(para[i : i + max_chars])
            continue

        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current)
            current = para

    if current:
        chunks.append(current)
    return chunks


def translate_schedule_to_english(
    tokenizer,
    model,
    kannada_text: str,
    max_new_tokens: int = 1024,
) -> str:
    """Translates Kannada radio schedule text to English chunk-by-chunk."""
    chunks = chunk_text(kannada_text)
    translated_parts: List[str] = []

    for chunk_idx, chunk in enumerate(chunks, 1):
        logger.debug("Translating chunk %d/%d (%d chars)...", chunk_idx, len(chunks), len(chunk))
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"<kannada_text>\n{chunk}\n</kannada_text>"},
        ]
        prompt_text = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        inputs = tokenizer(prompt_text, return_tensors="pt").to(model.device)

        with torch.no_grad():
            outputs = model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=tokenizer.eos_token_id,
            )

        gen_ids = outputs[0][inputs["input_ids"].shape[1] :]
        english = tokenizer.decode(gen_ids, skip_special_tokens=True).strip()
        english = normalize_kannada_numbers(english)
        if english:
            translated_parts.append(english)

    return "\n\n".join(translated_parts)


def translate_directory(
    txt_dir: Path,
    out_dir: Path,
    model_id: str = TRANSLATE_MODEL_ID,
) -> List[Path]:
    """Translates all Kannada .txt files in txt_dir to <basename>_english.txt, skipping existing."""
    if not txt_dir.is_dir():
        logger.error("Transcript directory not found: %s", txt_dir)
        sys.exit(1)

    out_dir.mkdir(parents=True, exist_ok=True)
    txt_files = sorted(
        p
        for p in txt_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".txt" and not p.stem.endswith("_english")
    )
    if not txt_files:
        logger.info("No Kannada .txt transcripts found in %s", txt_dir)
        return []

    pending: List[Tuple[Path, Path]] = []
    english_outputs: List[Path] = []
    skipped = 0

    for txt_path in txt_files:
        eng_path = out_dir / f"{txt_path.stem}_english.txt"
        english_outputs.append(eng_path)
        if eng_path.exists():
            logger.info("[skip] English transcript already exists: %s", eng_path.name)
            skipped += 1
        else:
            pending.append((txt_path, eng_path))

    if not pending:
        logger.info("Step 2 complete: 0 translated, %d skipped, 0 failed.", skipped)
        return [p for p in english_outputs if p.exists()]

    tokenizer, model = load_t4_translator(model_id)
    translated = 0
    failed = 0

    try:
        for idx, (txt_path, eng_path) in enumerate(pending, 1):
            logger.info("[%d/%d] Translating %s -> %s...", idx, len(pending), txt_path.name, eng_path.name)
            try:
                kannada_text = txt_path.read_text(encoding="utf-8")
                english_text = translate_schedule_to_english(tokenizer, model, kannada_text)
                eng_path.write_text(english_text, encoding="utf-8")
                logger.info("[ok] Saved English transcript: %s", eng_path.name)
                translated += 1
            except Exception as exc:
                logger.warning("Failed to translate %s: %s", txt_path.name, exc)
                failed += 1
    finally:
        free_gpu_memory(model, tokenizer)

    logger.info("Step 2 complete: %d translated, %d skipped, %d failed.", translated, skipped, failed)
    return [p for p in english_outputs if p.exists()]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Colab pipeline: WAV -> Kannada .txt -> English _english.txt."
    )
    parser.add_argument("--audio-dir", type=Path, default=AUDIO_DIR, help="Directory with .wav/.txt files.")
    parser.add_argument("--out-dir", type=Path, default=None, help="Output directory (defaults to audio-dir).")
    parser.add_argument("--asr-model", default=ASR_MODEL_ID, help="Hugging Face Whisper Kannada model ID.")
    parser.add_argument("--translate-model", default=TRANSLATE_MODEL_ID, help="Hugging Face LLM translator model ID.")
    parser.add_argument("--skip-asr", action="store_true", help="Skip WAV -> Kannada .txt step.")
    parser.add_argument("--skip-translate", action="store_true", help="Skip Kannada .txt -> English .txt step.")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable detailed debug logs.")
    args, _ = parser.parse_known_args()
    return args


def main() -> None:
    args = parse_args()
    out_dir = args.out_dir or args.audio_dir
    configure_logging(args.verbose)

    if not args.skip_asr:
        transcribe_directory(args.audio_dir, out_dir, model_id=args.asr_model)

    if not args.skip_translate:
        translate_directory(out_dir, out_dir, model_id=args.translate_model)


if __name__ == "__main__":
    main()
