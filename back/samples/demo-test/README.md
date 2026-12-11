# Sample para teste rápido

Este diretório contém exemplos de dados para testar a aplicação sem precisar
de imagens de provas escaneadas.

## gabarito.csv

Planilha com o gabarito do simulado (colunas obrigatórias: `questão`, `resposta`).
Opcionalmente inclua `área` para desagregar o desempenho (a `subárea` é
ignorada: o banco não tem onde guardá-la).

## ResultsByQuestion.csv

Planilha de respostas pronta para ser importada no banco. O formato é:

- `question` — identificador da questão (ex.: q1, q2…)
- `Área`, `Subárea`, `Gabarito` — meta-dados (copiados do gabarito, mas aqui
  cada linha pode repeti-los)
- Colunas com nomes de arquivo (ex.: `aluno1.png`) → cada uma é uma prova, de um
  aluno já cadastrado no corujao (achado pelo RA ou nome no campo `students`, ou
  pelo nome do arquivo)
- Células com os vereditos: `correct-X`, `incorrect-X`, `unmarked`

### Como testar com ResultsByQuestion.csv

1. Certifique-se que a API está rodando e ligada ao banco do corujao (variáveis
   `DB_*`, ver o README da raiz), com ao menos três alunos cadastrados:

   ```bash
   cd back && source .venv/bin/activate && python -m api.app
   ```

2. Importe o sample via a API:

   ```bash
   # No terminal, na raiz do projeto:
   curl -X POST http://localhost:8001/gradings/results-csv \
     -F "results_csv=@back/samples/demo-test/ResultsByQuestion.csv" \
     -F "exam_name=Demo 1" \
     -F "applied_on=2026-10-02" \
     -F 'students={"aluno1.png":"RA-1","aluno2.png":"RA-2","aluno3.png":"RA-3"}'
   ```

   Troque `RA-1`, `RA-2` e `RA-3` por RAs (ou nomes completos) de alunos do
   banco. Folhas de alunos não encontrados voltam em `warnings` e não são salvas.

3. No frontend, selecione o simulado "Demo 1" no dashboard para ver os gráficos.

4. Teste os filtros e a aba "Evolução" (adicione outro simulado e compare; a
   turma é o turno da matrícula de cada aluno).

### Como testar com imagens reais

Se você tiver imagens escaneadas das provas:

1. Nomeie cada imagem pelo RA do aluno (`2026001.png`, etc.)
2. Use a aba "Correção" da carteirinha para carregar o gabarito e as imagens

---

Para mais exemplos, veja `back/omrchecker/samples/` (o OMRChecker traz
diversos samples com template e imagens reais).

## ResultsByQuestion_2.csv

Demo 2 com desempenho melhorado para ilustrar a evolução:

- aluno1: subiu de 2/5 para 3/5 acertos (40% → 60%)
- aluno2: manteve 3/5 (60%)
- aluno3: subiu de 1/5 para 2/5 acertos (20% → 40%)

**No Demo 2:** 8/15 = 53.3% (vs 46.7% no Demo 1)

Importe assim:

```bash
curl -X POST http://localhost:8001/gradings/results-csv \
  -F "results_csv=@back/samples/demo-test/ResultsByQuestion_2.csv" \
  -F "exam_name=Demo 2" \
  -F "applied_on=2026-11-02" \
  -F 'students={"aluno1.png":"RA-1","aluno2.png":"RA-2","aluno3.png":"RA-3"}'
```

---

Para mais exemplos, veja `back/omrchecker/samples/` (o OMRChecker traz
diversos samples com template e imagens reais).
