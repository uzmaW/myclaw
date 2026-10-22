package main

import (
	"encoding/json"
	"fmt"
	"net/smtp"
	"os"
)

type Message struct {
	From    string   `json:"from"`
	To      []string `json:"to"`
	Subject string   `json:"subject"`
	Body    string   `json:"body"`
}

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func envInt(key string, fallback int) int {
	if v := os.Getenv(key); v != "" {
		var n int
		if _, err := fmt.Sscanf(v, "%d", &n); err == nil {
			return n
		}
	}
	return fallback
}

func main() {
	var msg Message
	dec := json.NewDecoder(os.Stdin)
	if err := dec.Decode(&msg); err != nil {
		fmt.Fprintf(os.Stderr, "bad request: %v\n", err)
		os.Exit(2)
	}
	host := envOr("SMTP_HOST", "localhost")
	port := envInt("SMTP_PORT", 25)
	user := os.Getenv("SMTP_USER")
	pass := os.Getenv("SMTP_PASS")
	from := msg.From
	if from == "" {
		from = user
	}
	if from == "" || len(msg.To) == 0 || msg.Subject == "" {
		fmt.Fprintln(os.Stderr, "missing required fields")
		os.Exit(2)
	}
	addr := fmt.Sprintf("%s:%d", host, port)
	var auth smtp.Auth
	if user != "" {
		auth = smtp.PlainAuth("", user, pass, host)
	}
	raw := fmt.Sprintf(
		"From: %s\r\nTo: %s\r\nSubject: %s\r\nMIME-Version: 1.0\r\nContent-Type: text/plain; charset=\"utf-8\"\r\n\r\n%s",
		from, join(msg.To), msg.Subject, msg.Body,
	)
	if err := smtp.SendMail(addr, auth, from, msg.To, []byte(raw)); err != nil {
		fmt.Fprintf(os.Stderr, "send failed: %v\n", err)
		os.Exit(1)
	}
	fmt.Println(`{"ok":true}`)
}

func join(addrs []string) string {
	out := ""
	for i, a := range addrs {
		if i > 0 {
			out += ", "
		}
		out += "<" + a + ">"
	}
	return out
}
