package main

import (
	"crypto/tls"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"sync"

	"github.com/exaring/ja4plus"
)

var tlsState sync.Map

func main() {
	targetURL, err := url.Parse("http://127.0.0.1:5000")
	if err != nil {
		log.Fatalf("Invalid backend URL: %v", err)
	}

	proxy := httputil.NewSingleHostReverseProxy(targetURL)

	// read the standard Director, to ensure custom headers are preserved
	originalDirector := proxy.Director
	proxy.Director = func(req *http.Request) {
		originalDirector(req)

		clientAddr := req.RemoteAddr
		ja4 := "unknown"

		// read JA4 with no deletion (HTTP/2 connection reuse)
		if val, ok := tlsState.Load(clientAddr); ok {
			ja4 = val.(string)
		}

		req.Header.Set("X-JA4-Fingerprint", ja4)
		req.Header.Set("X-Real-IP", clientAddr)
	}

	certFile := "/etc/letsencrypt/live/dionaea.garden/fullchain.pem"
	keyFile := "/etc/letsencrypt/live/dionaea.garden/privkey.pem"

	server := &http.Server{
		Addr:    ":443",
		Handler: proxy, // pass proxy as main handler
		TLSConfig: &tls.Config{
			GetConfigForClient: func(hello *tls.ClientHelloInfo) (*tls.Config, error) {
				fp := ja4plus.JA4(hello)
				clientAddr := hello.Conn.RemoteAddr().String()
				tlsState.Store(clientAddr, fp)
				return nil, nil
			},
		},
	}

	log.Println("Go Reverse Proxy listening on :443 for https://dionaea.garden...")
	log.Fatal(server.ListenAndServeTLS(certFile, keyFile))
}