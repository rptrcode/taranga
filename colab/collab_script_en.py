import re
from pathlib import Path
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

# 1. Paths in Google Drive (mount Drive first: drive.mount("/content/drive"))
INPUT_TXT_PATH = "/content/drive/MyDrive/kannada_audio/Program_Schedule/Program_Schedule_111126_1800_16k.txt"
OUTPUT_TXT_PATH = "/content/drive/MyDrive/kannada_audio/Program_Schedule/Program_Schedule_111126_1800_16k_english.txt"

MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"  # Or "Qwen/Qwen2.5-3B-Instruct" for faster runs

SYSTEM_PROMPT = """You are a precise Kannada-to-English translator for Kannada radio program schedules.
Translate the Kannada radio schedule text inside <kannada_text> into clear, natural English.
Preserve programme names, schedule details, names, and numbers accurately without adding commentary, explanations, or extra text.
NUMBER / TIME FORMAT RULE: Write times and schedule numbers as plain 4-digit numbers with NO colon (for example: 1030, 1130, 1525, 1570). Do not use colons like 11:30 or 15:70 when formatting schedule times/numbers.
Output ONLY the English translation."""

KANNADA_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")


def normalize_kannada_numbers(text: str) -> str:
    # Convert Kannada Unicode digits (೦-೯) to ASCII digits (0-9)
    text = text.translate(KANNADA_DIGITS)
    # Remove colons between numeric parts (e.g., "11:30" -> "1130", "15:70" -> "1570")
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", lambda m: f"{int(m.group(1)):02d}{m.group(2)}", text)
    return text


def load_t4_translator(model_id: str = MODEL_ID):
    assert torch.cuda.is_available(), "Switch Colab runtime to a GPU (T4) first."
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


def chunk_text(text: str, max_chars: int = 1200) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n+", text.strip()) if p.strip()]
    chunks: list[str] = []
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
    chunks = chunk_text(kannada_text)
    translated_parts: list[str] = []

    for chunk in chunks:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"<kannada_text>\n{chunk}\n</kannada_text>",
            },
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


if __name__ == "__main__":
    from google.colab import drive

    drive.mount("/content/drive")

    kannada_text = Path(INPUT_TXT_PATH).read_text(encoding="utf-8")
    tokenizer, model = load_t4_translator(MODEL_ID)
    english_text = translate_schedule_to_english(tokenizer, model, kannada_text)

    out_path = Path(OUTPUT_TXT_PATH)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(english_text, encoding="utf-8")

    print(english_text)
    print(f"\nSaved English translation to: {OUTPUT_TXT_PATH}")