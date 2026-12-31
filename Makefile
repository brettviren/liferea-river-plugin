# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

DEST ?= $(or $(XDG_DATA_HOME),$(HOME)/.local/share)/liferea/plugins/liferea-river

help:
	@echo "make install    copy the plugin to $(DEST)"
	@echo "make link       link it there instead, for development"
	@echo "make uninstall  remove it from there"
	@echo "make test       run the unit tests"

install: uninstall
	rsync --mkpath -a --exclude __pycache__ plugin/ LICENSE $(DEST)/

link: uninstall
	mkdir -p $(dir $(DEST))
	ln -s $(CURDIR)/plugin $(DEST)

uninstall:
	rm -rf $(DEST)

test:
	python3 -m unittest discover tests

.PHONY: help install link uninstall test
