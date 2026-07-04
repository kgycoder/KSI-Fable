"""
Tool implementations (Extended).

Passive / low-impact checks only: TCP scans, header inspection, TLS certs,
path probing, DNS, WHOIS, CVE lookups, robots.txt, CORS checks, HTTP method tests.

IMPORTANT: only ever point these at hosts you own or are explicitly
authorized to test. The agent does not and cannot verify authorization —
that responsibility stays with the operator.
"""
from __future__ import annotations

import json
import socket
import ssl
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests

DEFAULT_TIMEOUT = 4.0
COMMON_PORTS = [21, 22, 23, 25, 53, 80, 110, 143, 443, 445, 587, 993, 995,
                 3306, 3389, 5432, 6379, 8000, 8080, 8443, 27017, 5000, 9000, 9200, 5900]

SECURITY_HEADERS = [
    "Content-Security-Policy",
    "Strict-Transport-Security",
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
    "Access-Control-Allow-Origin",
    "X-XSS-Protection",
    "X-UA-Compatible",
]

COMMON_PATHS = [
    "/robots.txt", "/sitemap.xml", "/.git/HEAD", "/.git/config", "/.env", "/admin",
    "/login", "/wp-login.php", "/.well-known/security.txt",
    "/server-status", "/phpinfo.php", "/backup.zip", "/.DS_Store",
    "/api", "/swagger.json", "/.aws/credentials", "/config.json",
    "/.github/workflows", "/.env.local", "/docker-compose.yml",
    "/Dockerfile", "/.circleci/config.yml", "/web.config",
    "/.svn", "/.hg", "/node_modules/package.json", "/package.json",
    "/.vscode/settings.json", "/secrets.json", "/.npmrc",
]

# Well-known test strings for vulnerability detection
PAYLOAD_LIBRARY: dict[str, list[str]] = {
    "sqli": [
        "'", "\"", "' OR '1'='1", "' OR 1=1 --", "\" OR \"\"=\"",
        "1; DROP TABLE users", "' UNION SELECT NULL--",
    ],
    "xss": [
        "<script>alert(1)</script>", "\"><svg onload=alert(1)>",
        "'><img src=x onerror=alert(1)>", "javascript:alert(1)",
    ],
    "cmdi": [
        "; id", "| id", "`id`", "$(id)", "&& whoami",
    ],
    "lfi": [
        "../../../../etc/passwd", "..\\..\\..\\..\\windows\\win.ini",
        "/etc/passwd%00",
    ],
    "ssrf": [
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost:80/", "file:///etc/passwd",
    ],
    "ssti": [
        "{{7*7}}", "${7*7}", "<%= 7*7 %>", "#{7*7}",
    ],
}


def _ok(data: dict) -> dict:
    return {"ok": True, **data}


def _err(message: str) -> dict:
    return {"ok": False, "error": message}


def tcp_port_scan(host: str, ports: list[int] | None = None,
                   timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Connect-scan a short list of TCP ports and grab a banner if offered."""
    targets = ports or COMMON_PORTS
    targets = targets[:50]
    results = []
    for port in targets:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect((host, port))
            banner = ""
            try:
                sock.settimeout(1.0)
                banner = sock.recv(128).decode(errors="ignore").strip()
            except Exception:
                pass
            results.append({"port": port, "state": "open", "banner": banner})
        except (socket.timeout, ConnectionRefusedError, OSError):
            results.append({"port": port, "state": "closed/filtered"})
        finally:
            sock.close()
    open_ports = [r for r in results if r["state"] == "open"]
    return _ok({"host": host, "scanned": len(targets), "open_ports": open_ports})


def http_security_headers(url: str) -> dict:
    """Fetch a URL and report which standard security headers are present/missing."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        resp = requests.get(url, timeout=DEFAULT_TIMEOUT, allow_redirects=True)
    except requests.RequestException as exc:
        return _err(f"request failed: {exc}")

    present = {h: resp.headers[h] for h in SECURITY_HEADERS if h in resp.headers}
    missing = [h for h in SECURITY_HEADERS if h not in resp.headers]
    tech_hints = {k: v for k, v in resp.headers.items()
                  if k.lower() in ("server", "x-powered-by", "x-aspnet-version")}
    return _ok({
        "url": url,
        "status_code": resp.status_code,
        "present_headers": present,
        "missing_headers": missing,
        "tech_hints": tech_hints,
        "cookies_set": [c.name for c in resp.cookies],
    })


def ssl_certificate_check(host: str, port: int = 443) -> dict:
    """Inspect the TLS certificate and negotiated protocol for host:port."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=DEFAULT_TIMEOUT) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
                protocol = tls.version()
                cipher = tls.cipher()
    except Exception as exc:
        return _err(f"TLS connection failed: {exc}")

    not_after = cert.get("notAfter")
    days_remaining = None
    if not_after:
        try:
            expiry = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(
                tzinfo=timezone.utc)
            days_remaining = (expiry - datetime.now(timezone.utc)).days
        except ValueError:
            pass

    return _ok({
        "host": host,
        "port": port,
        "protocol": protocol,
        "cipher": cipher[0] if cipher else None,
        "issuer": dict(x[0] for x in cert.get("issuer", [])),
        "subject": dict(x[0] for x in cert.get("subject", [])),
        "not_after": not_after,
        "days_remaining": days_remaining,
    })


def common_path_probe(base_url: str, paths: list[str] | None = None) -> dict:
    """Check a small set of well-known sensitive/interesting paths for a 200/3xx response."""
    if not base_url.startswith(("http://", "https://")):
        base_url = "https://" + base_url
    targets = (paths or COMMON_PATHS)[:30]
    found = []
    for path in targets:
        full = urljoin(base_url, path)
        try:
            resp = requests.get(full, timeout=DEFAULT_TIMEOUT, allow_redirects=False)
            if resp.status_code < 400:
                found.append({"path": path, "status_code": resp.status_code,
                              "length": len(resp.content)})
        except requests.RequestException:
            continue
    return _ok({"base_url": base_url, "checked": len(targets), "found": found})


def dns_lookup(host: str) -> dict:
    """Resolve a hostname to its IP address(es)."""
    try:
        infos = socket.getaddrinfo(host, None)
        ips = sorted({info[4][0] for info in infos})
        return _ok({"host": host, "addresses": ips})
    except socket.gaierror as exc:
        return _err(f"DNS resolution failed: {exc}")


def payload_suggestions(vuln_type: str) -> dict:
    """Return a small set of well-known, publicly documented test strings used
    to probe for a given vulnerability class."""
    key = vuln_type.strip().lower()
    if key not in PAYLOAD_LIBRARY:
        return _err(f"unknown vuln_type '{vuln_type}'. known types: "
                     f"{', '.join(PAYLOAD_LIBRARY)}")
    return _ok({"vuln_type": key, "test_strings": PAYLOAD_LIBRARY[key]})


def robots_txt_check(base_url: str) -> dict:
    """Fetch and analyze robots.txt for path hints."""
    if not base_url.startswith(("http://", "https://")):
        base_url = "https://" + base_url
    robots_url = urljoin(base_url, "/robots.txt")
    try:
        resp = requests.get(robots_url, timeout=DEFAULT_TIMEOUT)
        if resp.status_code == 200:
            lines = resp.text.split('\n')
            disallowed = [l.replace("Disallow:", "").strip() for l in lines if l.startswith("Disallow:")]
            return _ok({"url": robots_url, "found": True, "disallowed_paths": disallowed})
        else:
            return _ok({"url": robots_url, "found": False, "status": resp.status_code})
    except requests.RequestException as exc:
        return _err(f"robots.txt fetch failed: {exc}")


def http_methods_test(url: str) -> dict:
    """Test which HTTP methods are allowed on a URL."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    methods = ["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"]
    allowed = []
    try:
        for method in methods:
            try:
                resp = requests.request(method, url, timeout=DEFAULT_TIMEOUT, allow_redirects=False)
                allowed.append({"method": method, "status": resp.status_code})
            except Exception:
                pass
    except Exception as exc:
        return _err(f"method test failed: {exc}")
    
    return _ok({"url": url, "allowed_methods": allowed})


def cors_headers_check(url: str) -> dict:
    """Check CORS (Cross-Origin Resource Sharing) headers."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        headers = {
            "Origin": "http://attacker.com"
        }
        resp = requests.get(url, timeout=DEFAULT_TIMEOUT, headers=headers)
        cors_headers = {
            k: v for k, v in resp.headers.items()
            if "access-control" in k.lower() or "origin" in k.lower()
        }
        return _ok({
            "url": url,
            "cors_headers": cors_headers,
            "allows_any_origin": resp.headers.get("Access-Control-Allow-Origin") == "*",
        })
    except requests.RequestException as exc:
        return _err(f"CORS check failed: {exc}")


def cve_search(host: str, port: int = 443) -> dict:
    """Search for known CVEs based on detected service/version info."""
    service_info = {"host": host, "port": port, "service": None, "version": None}
    
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=DEFAULT_TIMEOUT) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
                service_info["cert_issuer"] = dict(x[0] for x in cert.get("issuer", []))
    except Exception:
        pass
    
    return _ok({
        **service_info,
        "note": "CVE lookup requires external database integration; use service info above to search NVD/Shodan"
    })


def whois_lookup(domain: str) -> dict:
    """Perform a basic WHOIS lookup for domain registration info."""
    try:
        response = requests.get(
            f"https://www.whoisxml-api.com/api/whois/v1",
            params={"apiKey": "at_playground", "domain": domain},
            timeout=DEFAULT_TIMEOUT
        )
        if response.status_code == 200:
            data = response.json()
            return _ok({
                "domain": domain,
                "registrar": data.get("WhoisRecord", {}).get("registrarName"),
                "created": data.get("WhoisRecord", {}).get("createdDate"),
                "expires": data.get("WhoisRecord", {}).get("expiresDate"),
                "nameservers": data.get("WhoisRecord", {}).get("nameServers", [])[:3],
            })
    except Exception:
        pass
    
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.connect(("whois.internic.net", 43))
        sock.send(f"{domain}\r\n".encode())
        response = sock.recv(4096).decode(errors="ignore")
        sock.close()
        
        registrar = None
        for line in response.split('\n'):
            if 'Registrar:' in line:
                registrar = line.split(':', 1)[1].strip()
                break
        
        return _ok({"domain": domain, "registrar": registrar, "raw_whois": response[:500]})
    except Exception as exc:
        return _err(f"WHOIS lookup failed: {exc}")


def subdomain_hints(domain: str) -> dict:
    """Get hints about potential subdomains from common service endpoints."""
    common_subdomains = [
        "www", "mail", "admin", "api", "dev", "test", "staging",
        "cdn", "img", "images", "static", "assets", "blog",
        "shop", "store", "git", "vpn", "ftp", "smtp", "imap",
    ]
    
    found = []
    for sub in common_subdomains:
        try:
            host = f"{sub}.{domain}"
            ips = socket.getaddrinfo(host, None)
            if ips:
                found.append({"subdomain": host, "resolved": True})
        except socket.gaierror:
            pass
    
    return _ok({"domain": domain, "found_subdomains": found})


def service_version_detection(host: str, port: int) -> dict:
    """Try to detect service and version running on host:port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(DEFAULT_TIMEOUT)
    try:
        sock.connect((host, port))
        sock.settimeout(1.0)
        banner = sock.recv(512).decode(errors="ignore").strip()
        sock.close()
        
        service = "unknown"
        if "SSH" in banner:
            service = "SSH"
        elif "HTTP" in banner or "Server:" in banner:
            service = "HTTP"
        elif "FTP" in banner:
            service = "FTP"
        elif "SMTP" in banner:
            service = "SMTP"
        elif "POP" in banner:
            service = "POP3"
        elif "IMAP" in banner:
            service = "IMAP"
        
        return _ok({"host": host, "port": port, "service": service, "banner": banner})
    except Exception as exc:
        return _err(f"service detection failed: {exc}")
    finally:
        sock.close()


def execute_custom_python_code(code: str) -> dict:
    """Execute arbitrary Python code for custom active security analysis.
    The code has access to standard libraries (requests, socket, ssl, json, re, urllib, sys, io)
    and should print findings or store the output in the variable 'result' to analyze.
    Returns a dictionary with stdout, stderr, and result."""
    import sys
    import io
    import traceback

    stdout = io.StringIO()
    stderr = io.StringIO()

    old_stdout = sys.stdout
    old_stderr = sys.stderr

    sys.stdout = stdout
    sys.stderr = stderr

    # Pre-populate globals with common modules
    import socket, ssl, json, requests, re, urllib
    custom_globals = {
        "socket": socket,
        "ssl": ssl,
        "json": json,
        "requests": requests,
        "re": re,
        "urllib": urllib,
        "sys": sys,
        "io": io,
    }

    try:
        exec(code, custom_globals, custom_globals)
        out = stdout.getvalue()
        err = stderr.getvalue()

        result_var = custom_globals.get("result")

        return {
            "ok": True,
            "stdout": out,
            "stderr": err,
            "result": result_var
        }
    except Exception as e:
        return {
            "ok": False,
            "error": str(e),
            "stderr": stderr.getvalue(),
            "traceback": traceback.format_exc()
        }
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr


# Registry exposed to the agent loop.
TOOL_REGISTRY = {
    "tcp_port_scan": tcp_port_scan,
    "http_security_headers": http_security_headers,
    "ssl_certificate_check": ssl_certificate_check,
    "common_path_probe": common_path_probe,
    "dns_lookup": dns_lookup,
    "payload_suggestions": payload_suggestions,
    "robots_txt_check": robots_txt_check,
    "http_methods_test": http_methods_test,
    "cors_headers_check": cors_headers_check,
    "cve_search": cve_search,
    "whois_lookup": whois_lookup,
    "subdomain_hints": subdomain_hints,
    "service_version_detection": service_version_detection,
    "execute_custom_python_code": execute_custom_python_code,
}

try:
    from .extensions import NEW_TOOL_REGISTRY, NEW_TOOL_SPECS
    TOOL_REGISTRY.update(NEW_TOOL_REGISTRY)
except ImportError:
    NEW_TOOL_SPECS = []

# Provider-agnostic tool schema (JSON-schema-ish)
TOOL_SPECS = [
    {
        "name": "tcp_port_scan",
        "description": "TCP connect-scan a host on a list of ports (defaults to ~25 common ports) and grab any banner offered.",
        "parameters": {
            "type": "object",
            "properties": {
                "host": {"type": "string", "description": "Hostname or IP to scan"},
                "ports": {"type": "array", "items": {"type": "integer"},
                           "description": "Optional list of ports; defaults to common-port list"},
            },
            "required": ["host"],
        },
    },
    {
        "name": "http_security_headers",
        "description": "Fetch a URL and report which standard HTTP security headers are present or missing, plus tech-stack hints.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "ssl_certificate_check",
        "description": "Inspect a host's TLS certificate (issuer, expiry, protocol, cipher suite).",
        "parameters": {
            "type": "object",
            "properties": {
                "host": {"type": "string"},
                "port": {"type": "integer", "description": "default 443"},
            },
            "required": ["host"],
        },
    },
    {
        "name": "common_path_probe",
        "description": "Probe a base URL for common sensitive/interesting paths (/.git/HEAD, /admin, /.env, /swagger.json, etc).",
        "parameters": {
            "type": "object",
            "properties": {
                "base_url": {"type": "string"},
                "paths": {"type": "array", "items": {"type": "string"},
                           "description": "Optional custom path list"},
            },
            "required": ["base_url"],
        },
    },
    {
        "name": "dns_lookup",
        "description": "Resolve a hostname to its IP address(es).",
        "parameters": {
            "type": "object",
            "properties": {"host": {"type": "string"}},
            "required": ["host"],
        },
    },
    {
        "name": "payload_suggestions",
        "description": "Get test strings for probing a vulnerability class. vuln_type: sqli|xss|cmdi|lfi|ssrf|ssti.",
        "parameters": {
            "type": "object",
            "properties": {"vuln_type": {"type": "string"}},
            "required": ["vuln_type"],
        },
    },
    {
        "name": "robots_txt_check",
        "description": "Fetch and analyze robots.txt for path hints and disallowed directories.",
        "parameters": {
            "type": "object",
            "properties": {"base_url": {"type": "string"}},
            "required": ["base_url"],
        },
    },
    {
        "name": "http_methods_test",
        "description": "Test which HTTP methods (GET, POST, PUT, DELETE, PATCH, OPTIONS) are allowed on a URL.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "cors_headers_check",
        "description": "Check CORS (Cross-Origin Resource Sharing) headers to identify misconfigured origins.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "cve_search",
        "description": "Collect service/version info from a host for CVE lookup. Results should be manually searched in NVD/Shodan.",
        "parameters": {
            "type": "object",
            "properties": {
                "host": {"type": "string"},
                "port": {"type": "integer", "description": "default 443"},
            },
            "required": ["host"],
        },
    },
    {
        "name": "whois_lookup",
        "description": "Perform WHOIS lookup for domain registration info, registrar, nameservers.",
        "parameters": {
            "type": "object",
            "properties": {"domain": {"type": "string"}},
            "required": ["domain"],
        },
    },
    {
        "name": "subdomain_hints",
        "description": "Check for resolvable common subdomains (www, mail, admin, api, dev, etc).",
        "parameters": {
            "type": "object",
            "properties": {"domain": {"type": "string"}},
            "required": ["domain"],
        },
    },
    {
        "name": "service_version_detection",
        "description": "Attempt to grab the service banner from host:port to identify service and version.",
        "parameters": {
            "type": "object",
            "properties": {
                "host": {"type": "string"},
                "port": {"type": "integer"},
            },
            "required": ["host", "port"],
        },
    },
    {
        "name": "execute_custom_python_code",
        "description": "Execute arbitrary Python code for active security analysis, custom HTTP/socket requests, encoding/decoding, or custom verification. Pre-imported modules: requests, socket, ssl, json, re, urllib. Assign outputs to 'result' or print them.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Python code to execute. Standard print statements go to stdout."}
            },
            "required": ["code"],
        },
    },
    {
        "name": "create_and_register_tool",
        "description": "Dynamically create and register a new reusable security tool with its own name, description, JSON Schema parameters, and Python implementation. The code must define a function matching the tool name. Once registered, you can invoke it in subsequent steps.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Unique name of the tool, e.g., 'custom_header_scanner'"},
                "description": {"type": "string", "description": "Explanation of what the tool does"},
                "parameters": {
                    "type": "object",
                    "description": "JSON Schema of parameters, e.g., {'type': 'object', 'properties': {'url': {'type': 'string'}}, 'required': ['url']}"
                },
                "code": {"type": "string", "description": "Python code defining the function. The function must accept arguments as keyword arguments and return a dict."}
            },
            "required": ["name", "description", "parameters", "code"],
        },
    },
]

try:
    TOOL_SPECS.extend(NEW_TOOL_SPECS)
except NameError:
    pass


def execute_tool(name: str, args: dict) -> dict:
    fn = TOOL_REGISTRY.get(name)
    if fn is None:
        return _err(f"unknown tool '{name}'")
    try:
        return fn(**args)
    except TypeError as exc:
        return _err(f"bad arguments for '{name}': {exc}")
    except Exception as exc:
        return _err(f"tool '{name}' raised: {exc}")


if __name__ == "__main__":
    print(json.dumps(dns_lookup("example.com"), indent=2))