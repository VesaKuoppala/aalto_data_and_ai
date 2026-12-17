import sys
import argparse 
from pathlib import Path 
import time 
import urllib.error 
import urllib.request 
from urllib.parse import unquote, urlparse 
import re 
from email.message import Message 


CHUNK_SIZE = 1024 * 1024 # 1 MB
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.3"

def safe_name(name: str) -> str:
    """Sanitize a filename to be safe for the filesystem."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "download"

def filename_from_response(url: str, headers: Message) -> str:
    # Prefer the server-supplied name, fall back to the last URL path segmetn.
    cd = headers.get("Content-Disposition")
    if cd:
        msg = Message()
        msg["Content-Disposition"] = cd 
        name = msg.get_filename()
        if name:
            return safe_name(name)

    name = unquote(Path(urlparse(url).path).name)
    return safe_name(name or urlparse(url).netloc)

def unique_path(path: Path, taken: set[Path]) -> Path:
    # Avoid two different URLs with the same file name overwriting each other.
    candidate, i = path, 1
    while candidate in taken:
        candidate = path.with_name(f"{path.stem}_{i}{path.suffix}")
        i += 1 
    taken.add(candidate)
    return candidate


def read_links(path: Path) -> list[str]:
    """Read download links from a file."""
    links = []

    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            links.append(line)

    return links 

def download(url: str, out_dir: Path, taken: set[Path], overwrite: bool, retries: int, timeout: int) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last_err = None 

    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp: 
                target = unique_path(out_dir / filename_from_response(url, resp.headers), taken)
                if target.exists() and not overwrite:
                    print(f"  skip (exists): {target.name}")
                    return target

                tmp = target.with_suffix(target.suffix + ".part")
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0 
                with open(tmp, "wb") as f:
                    while chunk := resp.read(CHUNK_SIZE):
                        f.write(chunk)
                        done += len(chunk)
                        if total:
                            print(f"\r {target.name}: {done * 100 // total}%", end="", flush=True)
                            
                tmp.replace(target) # only a comlete file gets the final name 
                print(f"\r saved: {target.name} ({done:,} bytes=)".ljust(80))
                return target 

        except urllib.error.HTTPError as e:
            last_err = e 
            if 400 <= e.code < 500 and e.code != 429:
                break # client errors won't fix themsleves on retry 

        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last_err = e 

        if attempt < retries:
            wait = 2 ** attempt 
            print(f"  attempt {attempt} failed ({last_err}), retrying in {wait}s")
            time.sleep(wait)


        raise RuntimeError(f"failed after {attempt} attempt(s): {last_err}")




def main() -> int:

    p = argparse.ArgumentParser(description="Download data from a specified links file.")
    p.add_argument("links_file", type=Path, help="Path to the file containing download links.")
    p.add_argument("--out", type=Path, default=Path("data"), help="Output directory for downloaded files.")
    p.add_argument("--overwrite", action="store_true", help="Overwrite existing files if they already exist.")
    p.add_argument("--retries", type=int, default=3, help="Number of retries for failed downloads.")
    p.add_argument("--timeout", type=int, default=60, help="Timeout in seconds for each download attempt.")

    args = p.parse_args()
    print(args)

    if not args.links_file.is_file():
        print(f"Error: The specified links file '{args.links_file}' does not exist or is not a file.")
        return 1

    links = read_links(args.links_file)
    print(links)
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"{len(links)} link(s) -> {args.out.resolve()}")

    taken: set[Path] = set() 
    failed = [] 

    for i, url in enumerate(links, 1):
        print(f"[{i}/{len(links)}] {url}")
        try:
            download(url, args.out, taken, args.overwrite, args.retries, args.timeout)
        except Exception as e:
            print(f"Error downloading {url}: {e}")
            failed.append(url)

    print(f"\nDone: {len(links) - len(failed)} ok, {len(failed)} failed")

    if failed:
        (args.out / "failed_links.txt").write_text("\n".join(failed) + "\n", encoding="utf-8")
        print(f"Failed URLs written to {args.out / 'failed_links.txt'}")

    return 1 if failed else 0 

if __name__ == "__main__":
    sys.exit(main())
