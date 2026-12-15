import subprocess
import json

def test_yt_search():
    query = "Podcast and Chill Sol Phenduka wildest jokes"
    print(f"Searching YouTube for: {query}...")
    
    cmd = [
        "yt-dlp",
        f"ytsearch5:{query}", # Search for top 5 results
        "--dump-json",
        "--default-search", "ytsearch",
        "--no-playlist",
        "--ignore-errors"
    ]
    
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        hits = 0
        for line in result.stdout.strip().split('\n'):
            if line:
                video = json.loads(line)
                print(f"FOUND: {video.get('title')} (Uploaded: {video.get('upload_date')})")
                hits += 1
        
        print(f"\nTotal hits found: {hits}")
    except Exception as e:
        print(f"yt-dlp failed: {e}")

if __name__ == "__main__":
    test_yt_search()