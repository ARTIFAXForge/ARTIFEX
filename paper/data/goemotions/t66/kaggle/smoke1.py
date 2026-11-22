# Kaggle environment check for a planned study (T66). Uses made-up sentences only; no study data.
# Checks: GPUs, internet + Hugging Face download, and speed of a slot-filling protocol that reads
# P(true) for each of 28 emotion labels from a small instruct model in fp16.
import json
import os
import subprocess
import sys
import time

out = {"t0": time.time()}
print(subprocess.run(["nvidia-smi"], capture_output=True, text=True).stdout)
import torch
import transformers
out["torch"], out["transformers"], out["cuda"] = torch.__version__, transformers.__version__, torch.version.cuda
out["gpus"] = [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())]
print(out)

LABELS = ["admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity", "desire",
          "disappointment", "disapproval", "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief", "joy",
          "love", "nervousness", "optimism", "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral"]
SYSTEM = ("You annotate short Reddit comments for the emotions they express. For every emotion in the list, answer true "
          "if the comment expresses it and false otherwise; neutral is true only when no other emotion is expressed.\n"
          "Emotions: " + ", ".join(LABELS) + ".\nAnswer with a JSON object that has every emotion as a key, in this order.")
TEXTS = [f"made-up sentence {i}: " + s for i, s in enumerate(
    ["I can't believe they cancelled the show again, so annoying.", "Thank you so much, this made my day!",
     "Wow, I did not expect that at all.", "This is just a normal update about the schedule.",
     "I'm worried the test will be really hard tomorrow.", "Haha that cat video is hilarious.",
     "I'm so proud of my sister for finishing her degree.", "Ugh, that smell is disgusting."] * 8)]


def run_model(repo, batch=16, thinking_off=False):
    from huggingface_hub import snapshot_download
    from transformers import AutoModelForCausalLM, AutoTokenizer
    t = time.time()
    path = snapshot_download(repo)
    dl = time.time() - t
    tok = AutoTokenizer.from_pretrained(path)
    tok.padding_side = "left"
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(path, torch_dtype=torch.float16, device_map="cuda:0").eval()
    ids_true = tok.encode(" true", add_special_tokens=False)
    ids_false = tok.encode(" false", add_special_tokens=False)
    assert len(ids_true) == 1 and len(ids_false) == 1 and ids_true != ids_false, (ids_true, ids_false)
    keys = [tok.encode(("{\n" if k == 0 else ",\n") + f'"{lab}":', add_special_tokens=False) for k, lab in enumerate(LABELS)]

    def prompt(text):
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}]
        kw = {"enable_thinking": False} if thinking_off else {}
        try:
            s = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, **kw)
        except Exception:
            msgs = [{"role": "user", "content": SYSTEM + "\n\nComment: " + text}]
            s = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, **kw)
        return tok.encode(s, add_special_tokens=False)

    probs = []
    t = time.time()
    n_tok = 0
    with torch.no_grad():
        for b in range(0, len(TEXTS), batch):
            seqs = [prompt(x) + keys[0] for x in TEXTS[b:b + batch]]
            L = max(len(s) for s in seqs)
            n_tok += sum(len(s) for s in seqs)
            inp = torch.full((len(seqs), L), tok.pad_token_id, dtype=torch.long)
            att = torch.zeros((len(seqs), L), dtype=torch.long)
            for i, s in enumerate(seqs):
                inp[i, L - len(s):] = torch.tensor(s)
                att[i, L - len(s):] = 1
            inp, att = inp.cuda(), att.cuda()
            pos = (att.cumsum(-1) - 1).clamp(min=0)
            o = model(input_ids=inp, attention_mask=att, position_ids=pos, use_cache=True)
            past = o.past_key_values
            last = o.logits[:, -1, :]
            batch_p = []
            for k in range(len(LABELS)):
                lt, lf = last[:, ids_true[0]].float(), last[:, ids_false[0]].float()
                p = torch.sigmoid(lt - lf)
                batch_p.append(p.cpu().tolist())
                if k == len(LABELS) - 1:
                    break
                choice = torch.where(p > 0.5, ids_true[0], ids_false[0])
                step = torch.cat([choice[:, None], torch.tensor(keys[k + 1], device="cuda").repeat(len(seqs), 1)], dim=1)
                att = torch.cat([att, torch.ones_like(step)], dim=1)
                pos = (att.cumsum(-1) - 1)[:, -step.shape[1]:]
                o = model(input_ids=step, attention_mask=att, position_ids=pos, past_key_values=past, use_cache=True)
                past = o.past_key_values
                last = o.logits[:, -1, :]
            probs += [list(x) for x in zip(*batch_p)]
    sec = time.time() - t
    res = {"repo": repo, "download_s": round(dl, 1), "texts": len(TEXTS), "seconds": round(sec, 1),
           "texts_per_s": round(len(TEXTS) / sec, 2), "prompt_tokens_mean": round(n_tok / len(TEXTS), 1),
           "example": {LABELS[j]: round(probs[1][j], 3) for j in range(len(LABELS)) if probs[1][j] > 0.2},
           "labels_per_text": round(sum(sum(p > 0.5 for p in row) for row in probs) / len(probs), 2)}
    print(json.dumps(res))
    del model
    torch.cuda.empty_cache()
    return res


out["runs"] = []
for repo, off in [("Qwen/Qwen2.5-3B-Instruct", False), ("Qwen/Qwen3-4B", True), ("microsoft/Phi-3.5-mini-instruct", False)]:
    try:
        out["runs"].append(run_model(repo, thinking_off=off))
    except Exception as e:
        out["runs"].append({"repo": repo, "error": repr(e)[:500]})
        print("ERROR", repo, repr(e)[:500])
out["total_s"] = round(time.time() - out["t0"], 1)
json.dump(out, open("/kaggle/working/smoke.json", "w"), indent=1)
print(json.dumps(out)[:3000])
