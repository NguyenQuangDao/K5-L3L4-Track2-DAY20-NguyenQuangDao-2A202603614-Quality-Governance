package orders_authz

import rego.v1

default allow := false

known_principal if {
	is_object(input.principal)
	is_string(input.principal.principal_id)
	input.principal.principal_id == input.request.principal_id
}

valid_role if {
	input.principal.role == "agent"
}

valid_action if {
	input.request.action == "read"
}

valid_resource if {
	input.request.resource == "orders_agent"
}

valid_region if {
	is_string(input.principal.region)
	trim_space(input.principal.region) != ""
	input.request.region == input.principal.region
}

allow if {
	known_principal
	valid_role
	valid_action
	valid_resource
	valid_region
}

reason := "UNKNOWN_PRINCIPAL" if {
	not known_principal
} else := "ROLE_DENIED" if {
	not valid_role
} else := "ACTION_DENIED" if {
	not valid_action
} else := "RESOURCE_DENIED" if {
	not valid_resource
} else := "REGION_DENIED" if {
	not valid_region
} else := "ALLOW_REGION" if {
	true
}

region := input.principal.region if {
	allow
}
