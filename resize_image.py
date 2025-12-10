from PIL import Image
import os

# Открываем изображение
img_path = r"c:\Profsous_CHATOPENAI_DOWNLOAD\garant_header.jpg"
img = Image.open(img_path)

# Получаем текущий размер
width, height = img.size
print(f"Текущий размер: {width}x{height}")

# Уменьшаем до 70% от оригинала (можно настроить)
new_width = int(width * 0.7)
new_height = int(height * 0.7)

# Изменяем размер с сохранением качества
img_resized = img.resize((new_width, new_height), Image.Resampling.LANCZOS)

# Сохраняем
img_resized.save(img_path, quality=95)
print(f"Новый размер: {new_width}x{new_height}")
print("Изображение успешно уменьшено!")
