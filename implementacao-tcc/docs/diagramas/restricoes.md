# Restrições do DER físico

Gerado por `make er-diagram` (comando `export_er_diagram`). Não edite à mão.

Constraints e índices que o diagrama não representa, com o SQL que o Django executa no PostgreSQL.

| Tabela | Nome | SQL |
|---|---|---|
| `accounts_membership` | `membership_user_tenant_unique` | `ALTER TABLE "accounts_membership" ADD CONSTRAINT "membership_user_tenant_unique" UNIQUE ("tenant_id", "user_id")` |
| `accounts_membership` | `membership_role_or_admin` | `ALTER TABLE "accounts_membership" ADD CONSTRAINT "membership_role_or_admin" CHECK (("role_id" IS NOT NULL OR "is_tenant_admin"))` |
| `accounts_permission` | `permission_code_format` | `ALTER TABLE "accounts_permission" ADD CONSTRAINT "permission_code_format" CHECK ("code"::text ~ E'^[A-Z]+(_[A-Z]+)*\\.[A-Z]+(_[A-Z]+)*$')` |
| `accounts_role` | `role_code_format` | `ALTER TABLE "accounts_role" ADD CONSTRAINT "role_code_format" CHECK ("code"::text ~ '^[A-Z]+(_[A-Z]+)*$')` |
| `accounts_role` | `role_code_unique_per_tenant` | `ALTER TABLE "accounts_role" ADD CONSTRAINT "role_code_unique_per_tenant" UNIQUE ("tenant_id", "code")` |
| `accounts_role` | `role_name_unique_ci` | `CREATE UNIQUE INDEX "role_name_unique_ci" ON "accounts_role" ("tenant_id", (LOWER("name")))` |
| `accounts_rolepermission` | `role_permission_unique` | `ALTER TABLE "accounts_rolepermission" ADD CONSTRAINT "role_permission_unique" UNIQUE ("role_id", "permission_id")` |
| `accounts_user` | `user_email_unique_ci` | `CREATE UNIQUE INDEX "user_email_unique_ci" ON "accounts_user" ((LOWER("email")))` |
| `accounts_user` | `user_username_unique_ci` | `CREATE UNIQUE INDEX "user_username_unique_ci" ON "accounts_user" ((LOWER("username")))` |
| `audit_auditlog` | `audit_log_created_idx` | `CREATE INDEX "audit_log_created_idx" ON "audit_auditlog" ("created_at" DESC)` |
| `audit_auditlog` | `audit_log_user_idx` | `CREATE INDEX "audit_log_user_idx" ON "audit_auditlog" ("user_id", "created_at" DESC)` |
| `audit_auditlog` | `audit_log_action_idx` | `CREATE INDEX "audit_log_action_idx" ON "audit_auditlog" ("action", "created_at" DESC)` |
| `audit_auditlog` | `audit_log_resource_idx` | `CREATE INDEX "audit_log_resource_idx" ON "audit_auditlog" ("resource", "resource_id")` |
| `bookings_booking` | `booking_range_valid` | `ALTER TABLE "bookings_booking" ADD CONSTRAINT "booking_range_valid" CHECK ("starts_at" < ("ends_at"))` |
| `bookings_booking` | `booking_no_overlap` | `ALTER TABLE "bookings_booking" ADD CONSTRAINT "booking_no_overlap" EXCLUDE USING GIST ("space_id" WITH =, (TSTZRANGE("starts_at", "ends_at", '[)')) WITH &&)` |
| `bookings_bookingrequest` | `booking_request_range_valid` | `ALTER TABLE "bookings_bookingrequest" ADD CONSTRAINT "booking_request_range_valid" CHECK ("start_time" < ("end_time"))` |
| `bookings_bookingrequest` | `booking_request_suggestion_range_valid` | `ALTER TABLE "bookings_bookingrequest" ADD CONSTRAINT "booking_request_suggestion_range_valid" CHECK ((("suggested_end_time" IS NULL AND "suggested_start_time" IS NULL) OR "suggested_start_time" < ("suggested_end_time")))` |
| `bookings_bookingrequest` | `booking_request_owner_idx` | `CREATE INDEX "booking_request_owner_idx" ON "bookings_bookingrequest" ("requested_by_id", "created_at" DESC)` |
| `bookings_bookingrequest` | `booking_request_status_idx` | `CREATE INDEX "booking_request_status_idx" ON "bookings_bookingrequest" ("status", "date")` |
| `imports_import` | `import_operation_matches_status` | `ALTER TABLE "imports_import" ADD CONSTRAINT "import_operation_matches_status" CHECK ((("operation" IS NULL AND NOT ("status" = 'RECEBIDA')) OR ("operation" = 'PREVIA' AND "operation" IS NOT NULL AND "status" = 'RECEBIDA') OR ("operation" = 'ATUALIZACAO' AND "operation" IS NOT NULL AND "status" IN ('VALIDADA', 'PENDENTE')) OR ("operation" = 'CONFIRMACAO' AND "operation" IS NOT NULL AND "status" = 'VALIDADA')))` |
| `imports_import` | `import_kind_created_idx` | `CREATE INDEX "import_kind_created_idx" ON "imports_import" ("kind", "created_at" DESC)` |
| `imports_import` | `import_pending_operation_idx` | `CREATE INDEX "import_pending_operation_idx" ON "imports_import" ("next_attempt_at") WHERE "operation" IS NOT NULL` |
| `imports_importrow` | `import_row_line_unique` | `ALTER TABLE "imports_importrow" ADD CONSTRAINT "import_row_line_unique" UNIQUE ("parent_id", "line_number")` |
| `notices_notification` | `notification_recipient_read` | `CREATE INDEX "notification_recipient_read" ON "notices_notification" ("recipient_id", "read_at")` |
| `outbox_outboxentry` | `outbox_entry_pending_unique` | `CREATE UNIQUE INDEX "outbox_entry_pending_unique" ON "outbox_outboxentry" ("kind", "reference") WHERE "status" = 'A_ENVIAR'` |
| `outbox_outboxentry` | `outbox_entry_due_idx` | `CREATE INDEX "outbox_entry_due_idx" ON "outbox_outboxentry" ("status", "next_attempt_at")` |
| `schedule_allocation` | `allocation_unique` | `ALTER TABLE "schedule_allocation" ADD CONSTRAINT "allocation_unique" UNIQUE NULLS NOT DISTINCT ("semester_id", "class_group_id", "weekday", "time_slot_id", "subject_id", "valid_from")` |
| `schedule_allocation` | `allocation_space_idx` | `CREATE INDEX "allocation_space_idx" ON "schedule_allocation" ("semester_id", "space_id", "weekday")` |
| `schedule_allocation` | `allocation_slot_idx` | `CREATE INDEX "allocation_slot_idx" ON "schedule_allocation" ("semester_id", "weekday", "time_slot_id")` |
| `schedule_allocation` | `allocation_group_idx` | `CREATE INDEX "allocation_group_idx" ON "schedule_allocation" ("semester_id", "class_group_id")` |
| `schedule_allocation_teachers` | `schedule_allocation_teac_allocation_id_teacher_id_2917948b_uniq` | `ALTER TABLE "schedule_allocation_teachers" ADD CONSTRAINT "schedule_allocation_teac_allocation_id_teacher_id_2917948b_uniq" UNIQUE ("allocation_id", "teacher_id")` |
| `schedule_allocationexception` | `allocation_exception_unique` | `ALTER TABLE "schedule_allocationexception" ADD CONSTRAINT "allocation_exception_unique" UNIQUE ("allocation_id", "date")` |
| `schedule_classgroup` | `class_group_label_unique_ci` | `CREATE UNIQUE INDEX "class_group_label_unique_ci" ON "schedule_classgroup" ("course_id", (LOWER("label")))` |
| `schedule_classoffering` | `class_offering_unique` | `ALTER TABLE "schedule_classoffering" ADD CONSTRAINT "class_offering_unique" UNIQUE ("semester_id", "subject_id", "class_group_id")` |
| `schedule_classoffering` | `class_offering_group_idx` | `CREATE INDEX "class_offering_group_idx" ON "schedule_classoffering" ("semester_id", "class_group_id")` |
| `schedule_course` | `course_name_unique_ci` | `CREATE UNIQUE INDEX "course_name_unique_ci" ON "schedule_course" ("tenant_id", (LOWER("name")))` |
| `schedule_semester` | `semester_code_unique_per_tenant` | `ALTER TABLE "schedule_semester" ADD CONSTRAINT "semester_code_unique_per_tenant" UNIQUE ("tenant_id", "code")` |
| `schedule_semester` | `semester_period_valid` | `ALTER TABLE "schedule_semester" ADD CONSTRAINT "semester_period_valid" CHECK ((("end_date" IS NULL AND "start_date" IS NULL) OR ("end_date" IS NOT NULL AND "start_date" IS NOT NULL AND "start_date" <= ("end_date"))))` |
| `schedule_space` | `space_name_unique_ci` | `CREATE UNIQUE INDEX "space_name_unique_ci" ON "schedule_space" ("tenant_id", (LOWER("name")))` |
| `schedule_spacedecision` | `space_decision_unique_ci` | `CREATE UNIQUE INDEX "space_decision_unique_ci" ON "schedule_spacedecision" ("importation_id", (LOWER("found_name")))` |
| `schedule_spacename` | `space_alias_unique_ci` | `CREATE UNIQUE INDEX "space_alias_unique_ci" ON "schedule_spacename" ("tenant_id", (LOWER("name")))` |
| `schedule_subject` | `subject_name_unique_ci` | `CREATE UNIQUE INDEX "subject_name_unique_ci" ON "schedule_subject" ("tenant_id", (LOWER("name")))` |
| `schedule_teacher` | `teacher_name_unique_ci` | `CREATE UNIQUE INDEX "teacher_name_unique_ci" ON "schedule_teacher" ("tenant_id", (LOWER("name")))` |
| `schedule_teachingassignment` | `teaching_assignment_unique` | `ALTER TABLE "schedule_teachingassignment" ADD CONSTRAINT "teaching_assignment_unique" UNIQUE ("offering_id", "teacher_id")` |
| `schedule_teachingassignment` | `assignment_teacher_idx` | `CREATE INDEX "assignment_teacher_idx" ON "schedule_teachingassignment" ("teacher_id", "offering_id")` |
| `schedule_timeslot` | `time_slot_unique` | `ALTER TABLE "schedule_timeslot" ADD CONSTRAINT "time_slot_unique" UNIQUE ("semester_id", "start_time", "end_time")` |
| `schedule_timeslot` | `time_slot_start_before_end` | `ALTER TABLE "schedule_timeslot" ADD CONSTRAINT "time_slot_start_before_end" CHECK ("start_time" < ("end_time"))` |
| `system_settings_systemsetting` | `system_setting_unique` | `ALTER TABLE "system_settings_systemsetting" ADD CONSTRAINT "system_setting_unique" UNIQUE NULLS NOT DISTINCT ("tenant_id", "kind")` |
| `system_settings_systemsetting` | `system_setting_tenant_by_kind` | `ALTER TABLE "system_settings_systemsetting" ADD CONSTRAINT "system_setting_tenant_by_kind" CHECK ((("kind" = 'geral' AND "tenant_id" IS NOT NULL) OR ("kind" = 'smtp' AND "tenant_id" IS NULL)))` |

## Chaves compostas por campus

Criadas pela migration `tenancy.0004` (operação `TenantCompositeForeignKeys`), fora dos models: cada FK entre tabelas de campus também compara o `tenant_id`, para que nem SQL cru grave uma referência a outro campus. As FKs são verificadas no fim da transação, como as do Django.

| Tabela | Nome | SQL |
|---|---|---|
| `accounts_role` | `accounts_role_tenant_pk` | `ALTER TABLE "accounts_role" ADD CONSTRAINT "accounts_role_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `imports_import` | `imports_import_tenant_pk` | `ALTER TABLE "imports_import" ADD CONSTRAINT "imports_import_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `notices_notice` | `notices_notice_tenant_pk` | `ALTER TABLE "notices_notice" ADD CONSTRAINT "notices_notice_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_space` | `schedule_space_tenant_pk` | `ALTER TABLE "schedule_space" ADD CONSTRAINT "schedule_space_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_course` | `schedule_course_tenant_pk` | `ALTER TABLE "schedule_course" ADD CONSTRAINT "schedule_course_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_semester` | `schedule_semester_tenant_pk` | `ALTER TABLE "schedule_semester" ADD CONSTRAINT "schedule_semester_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_classgroup` | `schedule_classgroup_tenant_pk` | `ALTER TABLE "schedule_classgroup" ADD CONSTRAINT "schedule_classgroup_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_subject` | `schedule_subject_tenant_pk` | `ALTER TABLE "schedule_subject" ADD CONSTRAINT "schedule_subject_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_timeslot` | `schedule_timeslot_tenant_pk` | `ALTER TABLE "schedule_timeslot" ADD CONSTRAINT "schedule_timeslot_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_allocation` | `schedule_allocation_tenant_pk` | `ALTER TABLE "schedule_allocation" ADD CONSTRAINT "schedule_allocation_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_teacher` | `schedule_teacher_tenant_pk` | `ALTER TABLE "schedule_teacher" ADD CONSTRAINT "schedule_teacher_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_classoffering` | `schedule_classoffering_tenant_pk` | `ALTER TABLE "schedule_classoffering" ADD CONSTRAINT "schedule_classoffering_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `schedule_teachingassignment` | `schedule_teachingassignment_tenant_pk` | `ALTER TABLE "schedule_teachingassignment" ADD CONSTRAINT "schedule_teachingassignment_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `bookings_bookingrequest` | `bookings_bookingrequest_tenant_pk` | `ALTER TABLE "bookings_bookingrequest" ADD CONSTRAINT "bookings_bookingrequest_tenant_pk" UNIQUE ("tenant_id", "id")` |
| `accounts_membership` | `accounts_membership_role_id_same_tenant` | `ALTER TABLE "accounts_membership" ADD CONSTRAINT "accounts_membership_role_id_same_tenant" FOREIGN KEY ("tenant_id", "role_id") REFERENCES "accounts_role" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `accounts_rolepermission` | `accounts_rolepermission_role_id_same_tenant` | `ALTER TABLE "accounts_rolepermission" ADD CONSTRAINT "accounts_rolepermission_role_id_same_tenant" FOREIGN KEY ("tenant_id", "role_id") REFERENCES "accounts_role" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `imports_importrow` | `imports_importrow_parent_id_same_tenant` | `ALTER TABLE "imports_importrow" ADD CONSTRAINT "imports_importrow_parent_id_same_tenant" FOREIGN KEY ("tenant_id", "parent_id") REFERENCES "imports_import" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `notices_notification` | `notices_notification_notice_id_same_tenant` | `ALTER TABLE "notices_notification" ADD CONSTRAINT "notices_notification_notice_id_same_tenant" FOREIGN KEY ("tenant_id", "notice_id") REFERENCES "notices_notice" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_space` | `schedule_space_source_import_id_same_tenant` | `ALTER TABLE "schedule_space" ADD CONSTRAINT "schedule_space_source_import_id_same_tenant" FOREIGN KEY ("tenant_id", "source_import_id") REFERENCES "imports_import" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_spacename` | `schedule_spacename_space_id_same_tenant` | `ALTER TABLE "schedule_spacename" ADD CONSTRAINT "schedule_spacename_space_id_same_tenant" FOREIGN KEY ("tenant_id", "space_id") REFERENCES "schedule_space" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_classgroup` | `schedule_classgroup_course_id_same_tenant` | `ALTER TABLE "schedule_classgroup" ADD CONSTRAINT "schedule_classgroup_course_id_same_tenant" FOREIGN KEY ("tenant_id", "course_id") REFERENCES "schedule_course" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_timeslot` | `schedule_timeslot_semester_id_same_tenant` | `ALTER TABLE "schedule_timeslot" ADD CONSTRAINT "schedule_timeslot_semester_id_same_tenant" FOREIGN KEY ("tenant_id", "semester_id") REFERENCES "schedule_semester" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_allocation` | `schedule_allocation_semester_id_same_tenant` | `ALTER TABLE "schedule_allocation" ADD CONSTRAINT "schedule_allocation_semester_id_same_tenant" FOREIGN KEY ("tenant_id", "semester_id") REFERENCES "schedule_semester" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_allocation` | `schedule_allocation_class_group_id_same_tenant` | `ALTER TABLE "schedule_allocation" ADD CONSTRAINT "schedule_allocation_class_group_id_same_tenant" FOREIGN KEY ("tenant_id", "class_group_id") REFERENCES "schedule_classgroup" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_allocation` | `schedule_allocation_subject_id_same_tenant` | `ALTER TABLE "schedule_allocation" ADD CONSTRAINT "schedule_allocation_subject_id_same_tenant" FOREIGN KEY ("tenant_id", "subject_id") REFERENCES "schedule_subject" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_allocation` | `schedule_allocation_space_id_same_tenant` | `ALTER TABLE "schedule_allocation" ADD CONSTRAINT "schedule_allocation_space_id_same_tenant" FOREIGN KEY ("tenant_id", "space_id") REFERENCES "schedule_space" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_allocation` | `schedule_allocation_time_slot_id_same_tenant` | `ALTER TABLE "schedule_allocation" ADD CONSTRAINT "schedule_allocation_time_slot_id_same_tenant" FOREIGN KEY ("tenant_id", "time_slot_id") REFERENCES "schedule_timeslot" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_allocation_teachers` | `schedule_allocation_teachers_allocation_id_same_tenant` | `ALTER TABLE "schedule_allocation_teachers" ADD CONSTRAINT "schedule_allocation_teachers_allocation_id_same_tenant" FOREIGN KEY ("tenant_id", "allocation_id") REFERENCES "schedule_allocation" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_allocation_teachers` | `schedule_allocation_teachers_teacher_id_same_tenant` | `ALTER TABLE "schedule_allocation_teachers" ADD CONSTRAINT "schedule_allocation_teachers_teacher_id_same_tenant" FOREIGN KEY ("tenant_id", "teacher_id") REFERENCES "schedule_teacher" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_classoffering` | `schedule_classoffering_semester_id_same_tenant` | `ALTER TABLE "schedule_classoffering" ADD CONSTRAINT "schedule_classoffering_semester_id_same_tenant" FOREIGN KEY ("tenant_id", "semester_id") REFERENCES "schedule_semester" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_classoffering` | `schedule_classoffering_subject_id_same_tenant` | `ALTER TABLE "schedule_classoffering" ADD CONSTRAINT "schedule_classoffering_subject_id_same_tenant" FOREIGN KEY ("tenant_id", "subject_id") REFERENCES "schedule_subject" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_classoffering` | `schedule_classoffering_class_group_id_same_tenant` | `ALTER TABLE "schedule_classoffering" ADD CONSTRAINT "schedule_classoffering_class_group_id_same_tenant" FOREIGN KEY ("tenant_id", "class_group_id") REFERENCES "schedule_classgroup" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_teachingassignment` | `schedule_teachingassignment_offering_id_same_tenant` | `ALTER TABLE "schedule_teachingassignment" ADD CONSTRAINT "schedule_teachingassignment_offering_id_same_tenant" FOREIGN KEY ("tenant_id", "offering_id") REFERENCES "schedule_classoffering" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_teachingassignment` | `schedule_teachingassignment_teacher_id_same_tenant` | `ALTER TABLE "schedule_teachingassignment" ADD CONSTRAINT "schedule_teachingassignment_teacher_id_same_tenant" FOREIGN KEY ("tenant_id", "teacher_id") REFERENCES "schedule_teacher" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_allocationexception` | `schedule_allocationexception_allocation_id_same_tenant` | `ALTER TABLE "schedule_allocationexception" ADD CONSTRAINT "schedule_allocationexception_allocation_id_same_tenant" FOREIGN KEY ("tenant_id", "allocation_id") REFERENCES "schedule_allocation" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_spacedecision` | `schedule_spacedecision_importation_id_same_tenant` | `ALTER TABLE "schedule_spacedecision" ADD CONSTRAINT "schedule_spacedecision_importation_id_same_tenant" FOREIGN KEY ("tenant_id", "importation_id") REFERENCES "imports_import" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `schedule_spacedecision` | `schedule_spacedecision_space_id_same_tenant` | `ALTER TABLE "schedule_spacedecision" ADD CONSTRAINT "schedule_spacedecision_space_id_same_tenant" FOREIGN KEY ("tenant_id", "space_id") REFERENCES "schedule_space" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `bookings_bookingrequest` | `bookings_bookingrequest_teaching_assignment_id_same_tenant` | `ALTER TABLE "bookings_bookingrequest" ADD CONSTRAINT "bookings_bookingrequest_teaching_assignment_id_same_tenant" FOREIGN KEY ("tenant_id", "teaching_assignment_id") REFERENCES "schedule_teachingassignment" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `bookings_bookingrequest` | `bookings_bookingrequest_space_id_same_tenant` | `ALTER TABLE "bookings_bookingrequest" ADD CONSTRAINT "bookings_bookingrequest_space_id_same_tenant" FOREIGN KEY ("tenant_id", "space_id") REFERENCES "schedule_space" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `bookings_bookingrequest` | `bookings_bookingrequest_suggested_space_id_same_tenant` | `ALTER TABLE "bookings_bookingrequest" ADD CONSTRAINT "bookings_bookingrequest_suggested_space_id_same_tenant" FOREIGN KEY ("tenant_id", "suggested_space_id") REFERENCES "schedule_space" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `bookings_booking` | `bookings_booking_request_id_same_tenant` | `ALTER TABLE "bookings_booking" ADD CONSTRAINT "bookings_booking_request_id_same_tenant" FOREIGN KEY ("tenant_id", "request_id") REFERENCES "bookings_bookingrequest" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
| `bookings_booking` | `bookings_booking_space_id_same_tenant` | `ALTER TABLE "bookings_booking" ADD CONSTRAINT "bookings_booking_space_id_same_tenant" FOREIGN KEY ("tenant_id", "space_id") REFERENCES "schedule_space" ("tenant_id", "id") DEFERRABLE INITIALLY DEFERRED` |
