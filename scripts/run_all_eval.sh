#!/bin/zsh
# Stage D evaluation: full sequential run.
# Logs to results/eval/run.log; every suite checkpoints into results/eval/<suite>.json.
set -x
cd /Users/Ayesha/Desktop/plan2walk
PY=.venv/bin/python
LOG=results/eval/run.log
mkdir -p results/eval

echo "=== cv baseline $(date)" | tee -a $LOG
$PY scripts/run_eval.py cv 2>&1 | tee -a $LOG

echo "=== offline generation $(date)" | tee -a $LOG
$PY scripts/run_eval.py gen --model offline 2>&1 | tee -a $LOG

echo "=== VLM plan import $(date)" | tee -a $LOG
$PY scripts/run_eval.py import 2>&1 | tee -a $LOG

echo "=== generation qwen2.5:3b $(date)" | tee -a $LOG
$PY scripts/run_eval.py gen --model qwen2.5:3b 2>&1 | tee -a $LOG

echo "=== generation llama3.2 (50) $(date)" | tee -a $LOG
$PY scripts/run_eval.py gen --model llama3.2 --subset core50 2>&1 | tee -a $LOG

echo "=== edits: rules only $(date)" | tee -a $LOG
$PY scripts/run_eval.py edit --mode rules 2>&1 | tee -a $LOG

echo "=== edits: LLM only $(date)" | tee -a $LOG
$PY scripts/run_eval.py edit --mode llm 2>&1 | tee -a $LOG

echo "=== edits: hybrid (shipped) $(date)" | tee -a $LOG
$PY scripts/run_eval.py edit --mode hybrid 2>&1 | tee -a $LOG

echo "=== robustness $(date)" | tee -a $LOG
$PY scripts/run_eval.py robust 2>&1 | tee -a $LOG

echo "=== judge llama3.2 $(date)" | tee -a $LOG
$PY scripts/run_eval.py judge --judge llama3.2 --sample 30 2>&1 | tee -a $LOG

echo "=== judge qwen2.5:3b $(date)" | tee -a $LOG
$PY scripts/run_eval.py judge --judge qwen2.5:3b --sample 30 2>&1 | tee -a $LOG

echo "=== DONE $(date)" | tee -a $LOG
