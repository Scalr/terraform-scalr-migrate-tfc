#!/bin/bash

# Cross-platform migration script for Windows and Linux/macOS
# Supports Git Bash, WSL, Cygwin, MSYS2 on Windows and native bash on Unix-like systems
# Automatically detects Python 3.x installation and handles platform-specific paths

set -e

# Detect operating system
detect_os() {
    case "$(uname -s)" in
        CYGWIN*|MINGW32*|MINGW64*|MSYS*) OS="windows" ;;
        *) OS="unix" ;;
    esac
}

# Find Python executable
find_python() {
    local python_cmd=""
    
    # Try different Python commands in order of preference
    for cmd in python3.12 python3 python; do
        if command_exists "$cmd"; then
            # Check if it's Python 3.x
            local version
            version=$("$cmd" --version 2>&1 | grep -oE '[0-9]+\.[0-9]+' | head -1)
            local major_version
            major_version=$(echo "$version" | cut -d. -f1)
            if [ "$major_version" = "3" ]; then
                python_cmd="$cmd"
                break
            fi
        fi
    done
    
    if [ -z "$python_cmd" ]; then
        echo "Python 3.x is required but not found. Please install Python 3.x first."
        exit 1
    fi
    
    echo "$python_cmd"
}

# Get user home directory cross-platform
get_home_dir() {
    if [ "$OS" = "windows" ]; then
        echo "${USERPROFILE:-$HOME}"
    else
        echo "$HOME"
    fi
}

# Activate virtual environment cross-platform
activate_venv() {
    if [ "$OS" = "windows" ]; then
        source venv/Scripts/activate
    else
        source venv/bin/activate
    fi
}

# Check if command exists cross-platform
command_exists() {
    command -v "$1" >/dev/null 2>&1
}

# Initialize OS detection and Python command
detect_os
PYTHON_CMD=$(find_python)
USER_HOME=$(get_home_dir)

# Function to read credentials from file
read_tfrc_credentials() {
    local credentials_file="$USER_HOME/.terraform.d/credentials.tfrc.json"
    if [ -f "$credentials_file" ]; then
        # Check if jq is available
        if ! command_exists "jq"; then
            echo "Warning: jq is not available. Cannot read credentials from $credentials_file"
            echo "Please install jq or provide tokens manually via command line arguments."
            return
        fi
        
        # Read Scalr token only if not already provided via CLI or environment
        if [ -z "$SCALR_TOKEN" ]; then
            local scalr_token
            scalr_token=$(jq -r ".credentials.\"$SCALR_HOSTNAME\".token" "$credentials_file" 2>/dev/null)
            if [ "$scalr_token" != "null" ] && [ -n "$scalr_token" ]; then
                export SCALR_TOKEN="$scalr_token"
            fi
        fi

        if [ -z "$TFC_HOSTNAME" ]; then
          export TFC_HOSTNAME="app.terraform.io"
        fi

        # Read TFC token only if not already provided via CLI or environment
        if [ -z "$TFC_TOKEN" ]; then
            local tfc_token
            tfc_token=$(jq -r ".credentials.\"$TFC_HOSTNAME\".token" "$credentials_file" 2>/dev/null)
            if [ "$tfc_token" != "null" ] && [ -n "$tfc_token" ]; then
                export TFC_TOKEN="$tfc_token"
            fi
        fi
    fi
}

# Function to validate required parameters
validate_required_params() {
    local missing_params=()

    # --inventory only reads TFC/E
    if [ "$INVENTORY" != true ]; then
        if [ -z "$SCALR_HOSTNAME" ]; then
            missing_params+=("SCALR_HOSTNAME")
        fi

        if [ -z "$SCALR_TOKEN" ]; then
            missing_params+=("SCALR_TOKEN")
        fi
    fi
    
    if [ -z "$TFC_TOKEN" ]; then
        missing_params+=("TFC_TOKEN")
    fi
    
    if [ -z "$TFC_ORGANIZATION" ]; then
        missing_params+=("TFC_ORGANIZATION")
    fi
    
    if [ -z "$SCALR_ENVIRONMENT" ]; then
        missing_params+=("SCALR_ENVIRONMENT")
    fi
    
    if [ ${#missing_params[@]} -ne 0 ]; then
        echo "Missing required parameters: ${missing_params[*]}"
        exit 1
    fi
}

# Function to display help
show_help() {
    echo "Usage: $0 [OPTIONS]"
    echo "Migrate workspaces from TFC/E to Scalr"
    echo ""
    echo "Required options:"
    echo "  --scalr-hostname HOSTNAME   Scalr hostname"
    echo "  --scalr-token TOKEN         Scalr token"
    echo "  --tfc-hostname HOSTNAME     TFC/E hostname"
    echo "  --tfc-token TOKEN           TFC/E token"
    echo "  --tfc-organization ORG      TFC/E organization name"
    echo ""
    echo "Optional options:"
    echo "  --tfc-project PROJECT             TFC project name to filter workspaces by"
    echo "  --scalr-environment ENV           Scalr environment to create (default: TFC/E organization name)"
    echo "  --vcs-name NAME                   VCS identifier. Required for creation VCS-driven workspaces."
    echo "  --pc-name NAME                    Provider configuration name to link to workspaces"
    echo "  --pc-map FILE                     Workspace → provider configuration map from create-provider-configurations.sh"
    echo "  --skip-provider-credentials       Do not migrate variables a provider configuration already holds"
    echo "  --workspaces PATTERN              Workspaces to migrate (default: all)"
    echo "  --workspaces-file FILE            File with the exact names of the workspaces to migrate, one per line"
    echo "  --scalr-workspace-name NAME       Name of the migrated workspace in Scalr (default: the TFC/E workspace name)"
    echo "  --skip-backend-secrets            Skip creating shell variables in Scalr"
    echo "  --skip-tfc-lock                   Skip locking of the TFC/E workspaces after migration"
    echo "  --skip-post-migration             Skip post-migration Terraform steps (fmt, init, apply)"
    echo "  --apply-auto-approve              Run the post-migration apply with -auto-approve (no interactive prompt)"
    echo "  --skip-variable-sets              Skip migration of TFC variable sets to Scalr"
    echo "  --migrate-variable-sets-only      Migrate only TFC variable sets, skip workspaces, states and variables"
    echo "  --management-env-name NAME        Name of the management environment (default: scalr-admin)"
    echo "  --management-workspace-name NAME  Name of the management workspace (default: the Scalr environment name)"
    echo "  --disable-deletion-protection     Disable deletion protection in workspace resources"
    echo "  --skip-variables PATTERNS         Comma-separated list of variable keys to skip, or '*' to skip all variables"
    echo "  --agent-pool-name NAME            Scalr agent pool name"
    echo "  --use-opentofu                    Use OpenTofu for workspaces with Terraform version >= 1.6.0 instead of downgrading"
    echo "  --opentofu-version VERSION        If Opentofu is used, a version to migrate workspaces with Terraform => 1.6.0. Default: latest Opentofu version"
    echo "  --credentials-set-name NAME       The name of a variable set containing the Scalr credentials to perform migration of the sensitive environment variables. Default: Scalr-Creds"
    echo "  --team-map FILE                   JSON mapping of TFC/E teams and access levels to Scalr teams and roles"
    echo "  --team-access FILE                CSV or TSV list of the team access to grant, instead of reading it from TFC/E"
    echo "  --workspace-defaults FILE         JSON of Scalr workspace settings (type, ssh_key_id, ...) for new workspaces"
    echo "  --skip-run-triggers               Skip migration of TFC/E run triggers"
    echo "  --layout single|per-workspace     Generated code in main.tf (default) or one ws_<name>.tf file per workspace"
    echo "  --report-file FILE                Where to write the JSON report of the run"
    echo ""
    echo "Read-only modes (no post-migration steps):"
    echo "  --inventory                       Export TFC/E workspaces, team access, state consumers and run triggers to CSV/JSON"
    echo "  --inventory-dir DIR               Directory for the --inventory files (default: migration-inventory)"
    echo "  --inventory-format csv|tsv        Format of the --inventory tables (default: csv)"
    echo "  --dry-run                         Report what a migration would create, reuse or skip, without changing anything"
    echo "  --verify                          Check migrated workspaces against TFC/E"
    echo "  --verify-plan                     With --verify, also queue a plan-only run per workspace (creates runs)"
    echo ""
    echo "  --help                            Show this help message"
    echo ""
    echo "Example:"
    echo "  $0 --scalr-hostname app.scalr.io --scalr-token token --tfc-hostname app.terraform.io --tfc-token token --tfc-organization org --vcs-name vcs"
}

# Parse command line arguments
ARGS=()
while [[ $# -gt 0 ]]; do
    case $1 in
        # Handle equal-sign format first
        -v=*|-w=*|--*=*)
            # Extract parameter name and value
            param="${1#-}"   # Remove first -
            param="${param#-}"  # Remove second - if it exists
            param="${param%=*}"  # Remove =value part
            value="${1#*=}"
            # Convert parameter name to environment variable name
            env_var=$(echo "$param" | tr '[:lower:]' '[:upper:]' | tr '-' '_')
            # Handle special cases
            case $1 in
                -v=*|--vcs-name=*) env_var="SCALR_VCS_NAME" ;;
                -w=*|--workspaces=*) env_var="WORKSPACES" ;;
                --pc-name=*) env_var="SCALR_PC_NAME" ;;
                --pc-map=*) env_var="SCALR_PC_MAP" ;;
                --agent-pool-name=*) env_var="SCALR_AGENT_POOL_NAME" ;;
                --opentofu-version=*) env_var="SCALR_OPENTOFU_VERSION" ;;
                --credentials-set-name=*) env_var="SCALR_CREDENTIALS_SET_NAME" ;;
            esac
            export "$env_var"="$value"
            shift
            ;;
        # Handle space-separated format
        --scalr-hostname|--scalr-token|--scalr-environment|--tfc-hostname|--tfc-token|--tfc-organization|--tfc-project|--vcs-name|--pc-name|--pc-map|--workspaces|--management-env-name|--management-workspace-name|--skip-variables|--agent-pool-name|--opentofu-version|--credentials-set-name|--workspaces-file|--scalr-workspace-name|--report-file|--inventory-dir|--inventory-format|--team-map|--team-access|--workspace-defaults|--layout)
            param="${1#--}"  # Remove leading --
            env_var=$(echo "$param" | tr '[:lower:]' '[:upper:]' | tr '-' '_')
            case $1 in
                -v|--vcs-name) env_var="SCALR_VCS_NAME" ;;
                -w|--workspaces) env_var="WORKSPACES" ;;
                --pc-name) env_var="SCALR_PC_NAME" ;;
                --pc-map) env_var="SCALR_PC_MAP" ;;
                --agent-pool-name) env_var="SCALR_AGENT_POOL_NAME" ;;
                --opentofu-version) env_var="SCALR_OPENTOFU_VERSION" ;;
                --credentials-set-name) env_var="SCALR_CREDENTIALS_SET_NAME" ;;
            esac
            export "$env_var"="$2"
            case $env_var in
                *_TOKEN) echo "DEBUG: Setting $env_var=***" ;;
                *) echo "DEBUG: Setting $env_var=$2" ;;
            esac
            shift 2
            ;;
        # Handle short options with space
        -v|-w)
            case $1 in
                -v) env_var="SCALR_VCS_NAME" ;;
                -w) env_var="WORKSPACES" ;;
            esac
            export "$env_var"="$2"
            echo "DEBUG: Setting $env_var=$2"
            shift 2
            ;;
        # Handle boolean flags
        --skip-backend-secrets|--skip-tfc-lock|--skip-post-migration|--skip-variable-sets|--migrate-variable-sets-only|--disable-deletion-protection|--use-opentofu|--apply-auto-approve|--skip-provider-credentials|--skip-run-triggers|--inventory|--dry-run|--verify|--verify-plan)
            param="${1#--}"  # Remove leading --
            env_var=$(echo "$param" | tr '[:lower:]' '[:upper:]' | tr '-' '_')
            export "$env_var"=true
            shift
            ;;
        --help)
            show_help
            exit 0
            ;;
        *)
            ARGS+=("$1")
            shift
            ;;
    esac
done

# Set default values if not provided
if [ -z "$SCALR_ENVIRONMENT" ]; then
    if [ -n "$TFC_PROJECT" ]; then
        export SCALR_ENVIRONMENT="$TFC_PROJECT"
    else
        export SCALR_ENVIRONMENT="$TFC_ORGANIZATION"
    fi
fi

# Read credentials from file if not provided
read_tfrc_credentials

# Validate required parameters
validate_required_params

# Set default values if not provided
MANAGEMENT_ENV_NAME=${MANAGEMENT_ENV_NAME:-$DEFAULT_MANAGEMENT_ENV_NAME}

install_dependencies=false
# Create and activate virtual environment
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    "$PYTHON_CMD" -m venv venv
    install_dependencies=true
fi

echo "Activating virtual environment..."
activate_venv

# Install dependencies only on first execution
if [ "$install_dependencies" = true ]; then
    echo "Installing dependencies..."
    pip install -r requirements.txt
fi

# Build the command
CMD="\"$PYTHON_CMD\" migrator.py"
CMD="$CMD --scalr-hostname \"$SCALR_HOSTNAME\""
CMD="$CMD --scalr-token \"$SCALR_TOKEN\""
CMD="$CMD --scalr-environment \"$SCALR_ENVIRONMENT\""
CMD="$CMD --tfc-hostname \"$TFC_HOSTNAME\""
CMD="$CMD --tfc-token \"$TFC_TOKEN\""
CMD="$CMD --tfc-organization \"$TFC_ORGANIZATION\""
[ -n "$SCALR_VCS_NAME" ] && CMD="$CMD --vcs-name \"$SCALR_VCS_NAME\""
[ -n "$SCALR_PC_NAME" ] && CMD="$CMD --pc-name \"$SCALR_PC_NAME\""
[ -n "$SCALR_PC_MAP" ] && CMD="$CMD --pc-map \"$SCALR_PC_MAP\""
[ -n "$WORKSPACES" ] && CMD="$CMD -w \"$WORKSPACES\""
[ "$SKIP_BACKEND_SECRETS" = true ] && CMD="$CMD --skip-backend-secrets"
[ "$SKIP_TFC_LOCK" = true ] && CMD="$CMD --skip-tfc-lock"
[ -n "$MANAGEMENT_ENV_NAME" ] && CMD="$CMD --management-env-name \"$MANAGEMENT_ENV_NAME\""
[ -n "$MANAGEMENT_WORKSPACE_NAME" ] && CMD="$CMD --management-workspace-name \"$MANAGEMENT_WORKSPACE_NAME\""
[ "$DISABLE_DELETION_PROTECTION" = true ] && CMD="$CMD --disable-deletion-protection"
[ -n "$TFC_PROJECT" ] && CMD="$CMD --tfc-project \"$TFC_PROJECT\""
[ -n "$SKIP_VARIABLES" ] && CMD="$CMD --skip-variables \"$SKIP_VARIABLES\""
[ -n "$SCALR_AGENT_POOL_NAME" ] && CMD="$CMD --agent-pool-name \"$SCALR_AGENT_POOL_NAME\""
[ -n "$SCALR_OPENTOFU_VERSION" ] && CMD="$CMD --opentofu-version \"$SCALR_OPENTOFU_VERSION\""
[ -n "$SCALR_CREDENTIALS_SET_NAME" ] && CMD="$CMD --credentials-set-name \"$SCALR_CREDENTIALS_SET_NAME\""
[ "$USE_OPENTOFU" = true ] && CMD="$CMD --use-opentofu"
[ "$SKIP_POST_MIGRATION" = true ] && CMD="$CMD --skip-post-migration"
[ "$SKIP_VARIABLE_SETS" = true ] && CMD="$CMD --skip-variable-sets"
[ "$MIGRATE_VARIABLE_SETS_ONLY" = true ] && CMD="$CMD --migrate-variable-sets-only"
[ "$SKIP_PROVIDER_CREDENTIALS" = true ] && CMD="$CMD --skip-provider-credentials"
[ -n "$WORKSPACES_FILE" ] && CMD="$CMD --workspaces-file \"$WORKSPACES_FILE\""
[ -n "$SCALR_WORKSPACE_NAME" ] && CMD="$CMD --scalr-workspace-name \"$SCALR_WORKSPACE_NAME\""
[ -n "$REPORT_FILE" ] && CMD="$CMD --report-file \"$REPORT_FILE\""
[ -n "$INVENTORY_DIR" ] && CMD="$CMD --inventory-dir \"$INVENTORY_DIR\""
[ -n "$INVENTORY_FORMAT" ] && CMD="$CMD --inventory-format \"$INVENTORY_FORMAT\""
[ -n "$TEAM_MAP" ] && CMD="$CMD --team-map \"$TEAM_MAP\""
[ -n "$TEAM_ACCESS" ] && CMD="$CMD --team-access \"$TEAM_ACCESS\""
[ -n "$WORKSPACE_DEFAULTS" ] && CMD="$CMD --workspace-defaults \"$WORKSPACE_DEFAULTS\""
[ -n "$LAYOUT" ] && CMD="$CMD --layout \"$LAYOUT\""
[ "$SKIP_RUN_TRIGGERS" = true ] && CMD="$CMD --skip-run-triggers"
[ "$INVENTORY" = true ] && CMD="$CMD --inventory"
[ "$DRY_RUN" = true ] && CMD="$CMD --dry-run"
[ "$VERIFY" = true ] && CMD="$CMD --verify"
[ "$VERIFY_PLAN" = true ] && CMD="$CMD --verify-plan"

# Run the migrator. Exit code 2 means some workspaces failed while the others were migrated:
# the post-migration steps still import what was created, and the script exits with 2 at the end.
echo "Running migrator..."
MIGRATOR_EXIT_CODE=0
eval "$CMD" || MIGRATOR_EXIT_CODE=$?

# Deactivate virtual environment
deactivate

# The read-only modes have nothing to apply
if [ "$INVENTORY" = true ] || [ "$DRY_RUN" = true ] || [ "$VERIFY" = true ] || [ "$VERIFY_PLAN" = true ]; then
    exit $MIGRATOR_EXIT_CODE
fi

# Check if migration was successful
if [ $MIGRATOR_EXIT_CODE -eq 0 ] || [ $MIGRATOR_EXIT_CODE -eq 2 ]; then
    if [ $MIGRATOR_EXIT_CODE -eq 0 ]; then
        echo "Migration completed successfully!"
    else
        echo "Migration completed, but some workspaces failed. See the run report in ./generated-terraform/$SCALR_ENVIRONMENT/reports."
    fi

    # Run post-migration steps if not skipped
    if [ "$SKIP_POST_MIGRATION" != "true" ]; then
        echo "Starting post-migration steps..."

        # Navigate to the generated Terraform directory
        terraform_dir="./generated-terraform/$SCALR_ENVIRONMENT"
        cd "$terraform_dir" || exit 1

        TF_CMD="terraform"
        [ "$USE_OPENTOFU" = "true" ] && TF_CMD="tofu"

        APPLY_ARGS=()
        if [ "$APPLY_AUTO_APPROVE" = true ]; then
            APPLY_ARGS+=("-auto-approve" "-input=false")
        fi

        $TF_CMD fmt -list=false
        $TF_CMD init

        # Objects deleted and created again in Scalr outside the generated code: the state still
        # points at the deleted ones, so drop them and let the import blocks take the current ones.
        # State commands run locally, so the local binary may differ from the workspace's version.
        if [ -f stale-state.txt ]; then
            remaining=""
            while IFS= read -r address || [ -n "$address" ]; do
                address="${address%$'\r'}"
                [ -z "$address" ] && continue
                if [ -z "$($TF_CMD state list "$address" </dev/null 2>/dev/null)" ]; then
                    continue
                fi
                echo "Removing replaced object '$address' from the state, it is imported again"
                if ! $TF_CMD state rm -ignore-remote-version "$address" </dev/null; then
                    remaining="$remaining$address"$'\n'
                fi
            done < stale-state.txt
            if [ -n "$remaining" ]; then
                # Kept for the next run: the apply would try to create these objects again.
                printf '%s' "$remaining" > stale-state.txt
                echo "Could not remove the replaced objects listed in $(pwd)/stale-state.txt from the state." >&2
                echo "Remove them with '$TF_CMD state rm' and run '$TF_CMD apply' again." >&2
                exit 1
            fi
            rm -f stale-state.txt
        fi

        $TF_CMD apply "${APPLY_ARGS[@]}"

        echo "Post-migration steps completed successfully!"
    else
        echo "Skipping post-migration steps as requested."
    fi
else
    echo "Migration failed. Please check the errors above."
    exit 1
fi 

# 0, or 2 when some workspaces failed to migrate
exit $MIGRATOR_EXIT_CODE
