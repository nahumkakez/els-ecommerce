import sys, os
from PIL import Image

def slice_grid(image_path, cols, rows, out_dir, prefix="produit"):
    if not os.path.exists(image_path):
        print(f"❌ Introuvable : {image_path}")
        return
    os.makedirs(out_dir, exist_ok=True)
    img = Image.open(image_path)
    w, h = img.size
    cw, ch = w // cols, h // rows
    n = 1
    for r in range(rows):
        for c in range(cols):
            crop = img.crop((c * cw, r * ch, (c + 1) * cw, (r + 1) * ch))
            path = os.path.join(out_dir, f"{prefix}_{n:02d}.jpg")
            crop.save(path, "JPEG", quality=92)
            print(f"✅ {path}")
            n += 1
    print(f"\n🎉 {n - 1} produits découpés dans {out_dir}/")

if __name__ == "__main__":
    if len(sys.argv) != 5:
        print("Usage : python tools/slice_images.py <image> <cols> <rows> <dossier_sortie>")
        sys.exit(1)
    slice_grid(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])