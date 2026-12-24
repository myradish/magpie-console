location = /magpie-console { return 301 /magpie-console/; }
location ^~ /magpie-console/ {
    # OIDC callback query strings contain short-lived authorization codes.
    access_log off;
    client_max_body_size 2m;
    proxy_pass http://127.0.0.1:18425;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_read_timeout 45s;
}
