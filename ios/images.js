// Profile pictures and server icons: 48 x 48 RGBA pixels as base64, the only format the server accepts.

const EDGE = 48;
const BYTES = EDGE * EDGE * 4;

export function decode(encoded) {
  const raw = atob(encoded);
  if (raw.length !== BYTES) throw new Error("image");
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = EDGE;
  const pixels = Uint8ClampedArray.from(raw, (char) => char.charCodeAt(0));
  canvas.getContext("2d").putImageData(new ImageData(pixels, EDGE, EDGE), 0, 0);
  return canvas.toDataURL();
}

export async function encode(file) {
  const url = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const side = Math.min(image.naturalWidth, image.naturalHeight);
    if (!side) throw new Error("image");
    const left = (image.naturalWidth - side) / 2;
    const top = (image.naturalHeight - side) / 2;
    // Halve step by step. One jump from a 12 MP photo to 48 px looks jagged.
    let source = image, crop = [left, top, side, side], size = side;
    do {
      size = Math.max(EDGE, Math.min(1536, Math.floor(size / 2)));
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = size;
      const context = canvas.getContext("2d");
      context.imageSmoothingQuality = "high";
      context.drawImage(source, ...crop, 0, 0, size, size);
      source = canvas;
      crop = [0, 0, size, size];
    } while (size > EDGE);
    const { data } = source.getContext("2d").getImageData(0, 0, EDGE, EDGE);
    return btoa(String.fromCharCode(...data));
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function choosePicture() {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/*";
    input.onchange = () => resolve(input.files[0] || null);
    input.oncancel = () => resolve(null);
    input.click();
  });
}
