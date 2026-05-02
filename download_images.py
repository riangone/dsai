import json
import os
import re
from pathlib import Path
import httpx

# 读取车辆数据
with open('/home/ubuntu/ws/dsai/seeds/vehicles.json', 'r', encoding='utf-8') as f:
    vehicles = json.load(f)

# 图片保存目录
img_dir = Path('/home/ubuntu/ws/dsai/app/static/images/vehicles')
img_dir.mkdir(parents=True, exist_ok=True)

# 下载函数（支持重定向+多格式尝试）
def download_img(url: str) -> str:
    """下载图片到本地，返回本地路径，失败则返回原URL"""
    filename = os.path.basename(url)
    save_path = img_dir / filename
    if save_path.exists():
        return f"/static/images/vehicles/{filename}"
    
    # 生成可能的URL变体（解决404问题）
    possible_urls = [url]
    # 尝试去掉多余的后缀（如 _01_top）
    cleaned = re.sub(r'_\d+_top', '', url)
    if cleaned != url:
        possible_urls.append(cleaned)
    # 尝试替换车型目录为正确格式（如 mazda3 → mazda3）
    # 等等
    
    for try_url in possible_urls:
        try:
            with httpx.Client(timeout=15, follow_redirects=True) as client:
                resp = client.get(try_url)
                if resp.status_code == 200:
                    save_path.write_bytes(resp.content)
                    print(f"✅ 下载成功: {filename} (from {try_url})")
                    return f"/static/images/vehicles/{filename}"
                else:
                    print(f"❌ HTTP {resp.status_code} for {try_url}")
        except Exception as e:
            print(f"❌ 下载失败 {try_url}: {e}")
    # 全部失败，返回原URL（保留远程链接作为fallback）
    return url

# 遍历所有车辆下载图片
for v in vehicles:
    # 主图
    if v.get("image_url"):
        v["image_url"] = download_img(v["image_url"])
    # 多图数组
    if v.get("images"):
        v["images"] = [download_img(img) for img in v["images"]]

# 写回JSON（更新为本地路径）
with open('/home/ubuntu/ws/dsai/seeds/vehicles.json', 'w', encoding='utf-8') as f:
    json.dump(vehicles, f, ensure_ascii=False, indent=2)

print("🎉 所有图片处理完成")
