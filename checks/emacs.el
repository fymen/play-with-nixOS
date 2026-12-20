;;; emacs.el --- Offline checks for the packaged editor -*- lexical-binding: t; -*-
(require 'ob-tangle)
(require 'ox-latex)
(require 'use-package)

(dolist (library '("ghostel" "rexel" "embark" "agent-shell" "meta-agent-shell" "password-store"))
  (unless (locate-library library)
    (error "Missing Emacs library: %s" library)))

;; Read active Lisp in tangle order. Only load the export settings, never the full init.
(let ((forms 0) latex)
  (dolist (file (org-babel-tangle-file "emacs.org" nil "^emacs-lisp$"))
    (with-temp-buffer
      (insert-file-contents file)
      (emacs-lisp-mode)
      (check-parens)
      (goto-char (point-min))
      (while (progn (forward-comment (point-max)) (not (eobp)))
        (let ((form (read (current-buffer))))
          (cl-incf forms)
          (when (and (eq (car-safe form) 'use-package) (eq (cadr form) 'ox-latex))
            (setq latex form))))))
  (message "Read %d Lisp forms" forms)
  (unless latex (error "No active ox-latex configuration"))
  (eval latex t))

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
