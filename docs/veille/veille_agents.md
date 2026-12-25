# Veille — agents fiables pour la maintenance

MaintiDoc · Livrable 3 · Aymene ESSIFI et Oussama BANANI

## 1. Méthode

**Question de veille.** Comment donner des outils à un assistant documentaire sans perdre le contrôle des droits, des preuves et des actions ?

**Sources.** Douze sources ont été ouvertes le 25 décembre 2026 : six articles de recherche, quatre documentations ou spécifications officielles, un référentiel de sécurité et un article technique d'éditeur. Onze sont primaires. Le tableau `sources_veille.csv` donne pour chacune l'adresse, la date et l'apport.

**Sélection.** Une source est retenue si elle est accessible, si elle traite un des six thèmes et si elle mène à une décision vérifiable dans notre code. Les articles commerciaux sans protocole ont été écartés.

**Limites.** Pour les articles arXiv, nous avons lu le résumé, pas l'intégralité du texte. Les documentations en ligne ne portent pas de date de publication et peuvent changer. Les chiffres cités sont ceux des auteurs : ils n'ont pas été reproduits dans MaintiDoc.

## 2. Fiches thématiques

### Fiche 1 — Architecture des agents

Anthropic distingue deux familles [V01]. Dans un *workflow*, le code fixe le chemin et appelle le modèle à des endroits choisis. Dans un *agent*, le modèle décide lui-même des étapes et des outils. L'article recommande de commencer par la solution la plus simple et d'ajouter des conditions d'arrêt, comme un nombre maximal d'itérations.

**Décision MaintiDoc.** Nous avons choisi un workflow LangGraph. Les étapes sont peu nombreuses et connues à l'avance, et une erreur de choix d'outil aurait des conséquences. Le modèle vision retenu ne propose d'ailleurs pas l'appel d'outils dans Ollama. Les limites sont dans `config/budgets.yaml` : 3 appels MCP, 6 appels au modèle et 60 secondes.

**Contrepartie.** L'assistant ne sait pas inventer un parcours nouveau. Une demande qui sort des cas prévus aboutit à une question de précision ou à une abstention.

### Fiche 2 — Validation humaine

La fonction `interrupt()` de LangGraph suspend le graphe et enregistre son état grâce à un *checkpointer* [V02]. La reprise utilise `Command(resume=...)` avec le même `thread_id`. Point d'attention : à la reprise, le nœud recommence depuis sa première ligne. Tout effet de bord placé avant l'interruption serait donc exécuté deux fois. OWASP demande aussi une approbation humaine pour les actions à risque [V07].

**Décision MaintiDoc.** L'interruption occupe un nœud à part, sans effet de bord. La création se trouve dans le nœud suivant. Le serveur MCP exige en plus un jeton d'approbation signé, à usage unique, lié au contenu approuvé : rejouer la même approbation ne crée pas de second ticket.

**Contrepartie.** L'état est gardé en mémoire. Un redémarrage de l'API fait perdre les brouillons en attente ; la documentation conseille un checkpointer durable en production.

### Fiche 3 — Sécurité des outils et de MCP

Les bonnes pratiques MCP sont formelles sur deux points [V03] : un serveur qui met en œuvre l'autorisation doit vérifier toutes les requêtes entrantes, et une session ne doit pas servir d'authentification. Un serveur doit aussi refuser tout jeton qui n'a pas été émis pour lui. OWASP ajoute le moindre privilège et recommande de traiter les fonctions sensibles dans le code plutôt que par le modèle [V07].

**Décision MaintiDoc.** L'API signe pour chaque appel un jeton court, réservé au serveur MCP et différent du jeton de l'utilisateur. Le serveur vérifie ce jeton puis applique lui-même les droits sur l'équipement. Trois outils seulement sont exposés, sans requête SQL libre.

**Contrepartie.** Le secret de signature est partagé par l'API et le serveur MCP. Un déploiement réel demanderait un fournisseur d'identité.

### Fiche 4 — Injection indirecte

Greshake et ses coauteurs ont montré que des consignes cachées dans des données récupérées peuvent modifier le comportement d'une application et ses appels d'API [V04]. AgentDojo a transformé ce risque en banc d'essai : 97 tâches et 629 cas de test de sécurité [V05]. CaMeL propose de protéger le système autour du modèle : les données non fiables ne peuvent pas changer le déroulement du programme. Sur AgentDojo, cette défense résout 77 % des tâches avec une sécurité prouvable, contre 84 % pour un système sans défense [V06].

**Décision MaintiDoc.** Nous reprenons le principe, pas le système CaMeL. Seule la question de l'utilisateur, analysée par des règles, peut déclencher un outil. Le texte d'un PDF, d'une photo ou d'un ticket reste une donnée. Les passages qui ressemblent à une consigne sont retirés avant l'appel au modèle et signalés à l'utilisateur.

**Contrepartie.** Le filtre repose sur des motifs et peut manquer une formulation nouvelle. C'est la séparation entre données et décisions qui protège, pas le filtre seul.

### Fiche 5 — Sorties structurées et citations

Ollama accepte un schéma JSON dans le champ `format` et conseille de valider la réponse avec Pydantic et de baisser la température [V08]. Un JSON valide n'est pourtant pas une réponse vraie. Le banc ALCE rapporte que, sur le jeu ELI5, même les meilleurs modèles testés n'ont pas un support complet de leurs citations dans 50 % des cas [V09].

**Décision MaintiDoc.** Le schéma limite les citations aux identifiants des sources transmises. Le code vérifie ensuite que la source existe, qu'elle est autorisée et que les nombres, unités et codes de la réponse y figurent. En cas d'échec, l'utilisateur reçoit un extrait exact du document.

**Contrepartie.** Ces contrôles portent sur les mots et les valeurs. Ils ne garantissent pas qu'une phrase soit bien interprétée.

### Fiche 6 — Évaluation et observabilité

Ragas évalue séparément la récupération et l'usage fidèle des passages [V11]. L'étude MT-Bench trouve plus de 80 % d'accord entre un juge de niveau GPT-4 et l'humain, mais décrit des biais de position, de verbosité et d'auto-préférence [V10]. MLflow Tracing enregistre les entrées, les sorties et les métadonnées de chaque étape intermédiaire, ce qui aide à localiser une erreur [V12].

**Décision MaintiDoc.** Quinze scénarios passent par l'API réelle. Le statut, les citations et les outils sont comparés à une référence écrite avant l'exécution. Les traces MLflow gardent les étapes, les versions et les durées, sans jeton ni photo.

**Contrepartie.** Quinze cas sur un corpus synthétique montrent si les règles sont respectées. Ils ne mesurent pas une performance sur le terrain.

## 3. Tableau de synthèse

| Pratique | Source | Application dans MaintiDoc | Statut |
|---|---|---|---|
| Préférer un chemin fixé par le code quand les étapes sont connues | V01 | Graphe LangGraph, aucun outil confié au modèle | Adoptée |
| Fixer des conditions d'arrêt | V01 | `config/budgets.yaml`, sortie contrôlée en cas de dépassement | Adoptée |
| Placer l'effet de bord après l'interruption | V02 | Nœuds `attendre_approbation` puis `creer_ticket` | Adoptée |
| Utiliser un checkpointer durable | V02 | État en mémoire seulement | Reportée |
| Vérifier l'autorisation à chaque appel d'outil | V03, V07 | Jeton signé et contrôle des droits dans le serveur MCP | Adoptée |
| Empêcher les données de modifier le flux | V04, V06 | Outils déclenchés par la seule question de l'utilisateur | Adoptée (principe) |
| Tester avec des attaques | V05, V07 | Tests d'injection par document, par question et par résultat MCP | Adoptée |
| Contraindre la sortie puis la valider | V08 | Schéma JSON transmis à Ollama, validation Pydantic | Adoptée |
| Vérifier le support des citations | V09 | Contrôle de l'existence, des droits, des nombres et des codes | Adoptée (contrôle lexical) |
| Séparer récupération et génération dans l'évaluation | V11 | Mesures de recherche au livrable 2, mesures de l'agent au livrable 3 | Adoptée |
| Employer un modèle comme juge | V10 | Écarté : un petit modèle local jugerait ses propres réponses | Écartée |
| Tracer chaque étape | V12 | Traces MLflow de l'agent | Adoptée |

## 4. Conclusion

Les sources convergent : la fiabilité d'un agent dépend surtout de ce que le système interdit autour du modèle. Dans MaintiDoc, le modèle rédige ; le code décide des étapes, des droits, des preuves et des actions. Trois améliorations sont prioritaires avant un usage réel : un checkpointer durable, un fournisseur d'identité et un contrôle sémantique des citations.

## 5. Sources

- **V01** — Anthropic, *Building effective agents*, 2024-12-19. <https://www.anthropic.com/engineering/building-effective-agents>
- **V02** — LangChain, *Interrupts (LangGraph, documentation Python)*, non datée. <https://docs.langchain.com/oss/python/langgraph/interrupts>
- **V03** — Model Context Protocol, *Security Best Practices (Model Context Protocol)*, non datée (renvoie à la spécification 2025-11-25). <https://modelcontextprotocol.io/specification/2025-06-18/basic/security_best_practices>
- **V04** — Greshake et al., *Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection*, 2023-02-23. <https://arxiv.org/abs/2302.12173>
- **V05** — Debenedetti et al., *AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents*, 2024-06-19. <https://arxiv.org/abs/2406.13352>
- **V06** — Debenedetti et al., *Defeating Prompt Injections by Design (CaMeL)*, 2025-03-24. <https://arxiv.org/abs/2503.18813>
- **V07** — OWASP Gen AI Security Project, *LLM01:2025 Prompt Injection*, 2025. <https://genai.owasp.org/llmrisk/llm01-prompt-injection/>
- **V08** — Ollama, *Structured Outputs (documentation Ollama)*, non datée. <https://docs.ollama.com/capabilities/structured-outputs>
- **V09** — Gao et al., *Enabling Large Language Models to Generate Text with Citations (ALCE)*, 2023-05-24. <https://arxiv.org/abs/2305.14627>
- **V10** — Zheng et al., *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*, 2023-06-09. <https://arxiv.org/abs/2306.05685>
- **V11** — Es et al., *Ragas: Automated Evaluation of Retrieval Augmented Generation*, 2023-09-26. <https://arxiv.org/abs/2309.15217>
- **V12** — MLflow, *MLflow Tracing (documentation)*, non datée. <https://mlflow.org/docs/latest/genai/tracing/>
