;;; emacs.el --- Offline checks for the packaged editor -*- lexical-binding: t; -*-
(require 'ob-tangle)
(require 'ox-latex)
(require 'use-package)
(require 'server)

(with-temp-buffer
  (insert-file-contents "early-init.el")
  (emacs-lisp-mode)
  (check-parens)
  (goto-char (point-min))
  (when (re-search-forward "@[[:alnum:]_-]+@" nil t)
    (error "Unresolved theme placeholder")))

(dolist (library '("ghostel" "rexel" "embark" "agent-shell" "meta-agent-shell" "password-store"))
  (unless (locate-library library)
    (error "Missing Emacs library: %s" library)))

;; Read active Lisp in tangle order. Only load the export settings and local socket helper.
(let ((forms 0) latex socket-helper)
  (dolist (file (org-babel-tangle-file "emacs.org" nil "^emacs-lisp$"))
    (with-temp-buffer
      (insert-file-contents file)
      (emacs-lisp-mode)
      (check-parens)
      (goto-char (point-min))
      (while (progn (forward-comment (point-max)) (not (eobp)))
        (let ((form (read (current-buffer))))
          (cl-incf forms)
          (when (and (eq (car-safe form) 'defun) (eq (cadr form) 'my/meta-agent-shell-socket))
            (setq socket-helper form))
          (when (and (eq (car-safe form) 'use-package) (eq (cadr form) 'ox-latex))
            (setq latex form))))))
  (message "Read %d Lisp forms" forms)
  (unless latex (error "No active ox-latex configuration"))
  (unless socket-helper (error "No local socket helper"))
  (eval socket-helper t)
  (eval latex t))

;; Exercise emacsclient against this isolated batch instance only.
(let* ((server-socket-dir (make-temp-file "agent-server-" t))
       (server-name "test")
       (server-use-tcp nil)
       (server-process nil)
       (process-environment (copy-sequence process-environment)))
  (unwind-protect
      (let ((socket (my/meta-agent-shell-socket)))
        (unless (and (equal socket (expand-file-name
                                    (format "meta-agent-%d" (emacs-pid)) server-socket-dir))
                     (equal socket (my/meta-agent-shell-socket)))
          (error "Expected a reusable instance-specific socket"))
        (setenv "EMACS_SOCKET_NAME" socket)
        (with-temp-buffer
          (let ((client (make-process :name "local-client" :buffer (current-buffer)
                                      :command '("emacsclient" "--eval" "(emacs-pid)")
                                      :sentinel #'ignore :noquery t)))
            (while (process-live-p client) (accept-process-output nil 0.1))
            (unless (and (zerop (process-exit-status client))
                         (equal (number-to-string (emacs-pid)) (string-trim (buffer-string))))
              (error "emacsclient failed to reach this instance")))))
    (when (and server-process (process-live-p server-process))
      (server-force-delete))))

(unless (and (equal org-latex-default-class "article-cn")
             (cl-every (lambda (cmd) (string-match-p " -no-shell-escape " cmd))
                       org-latex-pdf-process))
  (error "Expected Chinese export without shell escape"))

(with-temp-buffer
  (setq buffer-file-name (expand-file-name "example.org"))
  (org-mode)
  (insert "#+TITLE: 中文测试\n#+OPTIONS: toc:nil\n\n"
          "公式 \\(x^2 + y^2\\) 与 /楷体/ 示例。\n\n"
          "#+begin_src nix\n# 长行换行测试\nvalue = \"" (make-string 160 ?a) "\";\n#+end_src\n")
  (let ((org-export-use-babel nil)
        (org-latex-remove-logfiles nil))
    (org-latex-export-to-pdf)))
